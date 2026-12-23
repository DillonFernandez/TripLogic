from __future__ import annotations

import asyncio
from collections import Counter
from typing import Any
from fastapi import HTTPException

from app.conversation_models import TravelContext
from app.conversation_recommendation_adapter import (
    build_recommendation_tasks,
)
from app.open_places import share_places
from app.recommendation_engine import (
    DEFAULT_RECOMMENDATION_RESULTS,
    MAXIMUM_ROUTE_MATRIX_CANDIDATES,
    TOP_RECOMMENDATION_RESULTS,
    generate_recommendations,
)
from app.traveller_preferences import usual_preferences


async def generate_conversation_recommendations(
    context: TravelContext,
    *,
    include_internal_route_matrix: bool = False,
    traveller_preferences: dict | None = None,
    fyp_demo: bool = False,
) -> list[dict[str, Any]]:
    """
    Generate recommendations for every confirmed request group.

    OpenAI is not involved here. The trusted context is converted
    into validated RecommendationRequest models before provider
    services are called.
    """

    tasks = build_recommendation_tasks(context)
    if context.use_usual_preferences and traveller_preferences:
        groups = {group.id: group for group in context.request_groups}
        for task in tasks:
            task.request.attach_usual_preferences(
                usual_preferences(traveller_preferences, context, groups[task.request_group_id]),
                fyp_demo=fyp_demo and traveller_preferences.get("learningEnabled", True) is True,
            )

    # Groups of one kind can reach the same places, so each looks further and they share the results.
    kinds = Counter(task.request.recommendation_type for task in tasks)
    sharing = [] if include_internal_route_matrix else [
        index for index, task in enumerate(tasks) if kinds[task.request.recommendation_type] > 1]

    results = await asyncio.gather(
        *[
            generate_recommendations(
                task.request,
                requested_count=MAXIMUM_ROUTE_MATRIX_CANDIDATES if index in sharing else task.requested_count,
                include_internal_route_matrix=(include_internal_route_matrix),
                explicit_place_name=task.traveller_query,
            )
            for index, task in enumerate(tasks)
        ],
        return_exceptions=True,
    )

    await asyncio.to_thread(_share_between_groups, tasks, results, sharing)

    grouped_results: list[dict[str, Any]] = []

    for task, result in zip(
        tasks,
        results,
        strict=True,
    ):
        if isinstance(result, HTTPException) and (result.status_code == 429 or result.status_code >= 500):
            result = {
                "recommendationType": task.request.recommendation_type,
                "count": 0, "topRecommendations": [], "moreRecommendations": [],
                "message": f"Verified recommendations for {task.traveller_query or task.request.recommendation_type} are unavailable right now.",
            }
        elif isinstance(result, BaseException):
            raise result
        limited_result = _limit_recommendation_result(
            result=result,
            requested_count=task.requested_count,
        )

        grouped_results.append(
            {
                "requestGroupId": task.request_group_id,
                "recommendationType": (task.request.recommendation_type),
                "travellerQuery": task.traveller_query,
                "requestedCount": task.requested_count,
                "required": task.required,
                "result": limited_result,
            }
        )

    return grouped_results


def _share_between_groups(tasks, results, sharing: list[int]) -> None:
    """Show each place in one group only."""
    by_kind: dict[str, list[int]] = {}
    for index in sharing:
        if isinstance(results[index], dict):
            by_kind.setdefault(tasks[index].request.recommendation_type, []).append(index)
    for kind, indexes in by_kind.items():
        rankings = [[*results[i].get("topRecommendations", []), *results[i].get("moreRecommendations", [])]
                    for i in indexes]
        for index, before, places in zip(indexes, rankings, share_places(rankings, kind)):
            places = [{**place, "rank": rank} for rank, place in enumerate(places, 1)][
                :tasks[index].requested_count or DEFAULT_RECOMMENDATION_RESULTS]
            results[index] = {
                **results[index], "count": len(places),
                "topRecommendations": places[:TOP_RECOMMENDATION_RESULTS],
                "moreRecommendations": places[TOP_RECOMMENDATION_RESULTS:],
                **({"message": "The places found here are already shown in another group."}
                   if before and not places else {}),
            }


def _limit_recommendation_result(
    *,
    result: dict[str, Any],
    requested_count: int | None,
) -> dict[str, Any]:
    if requested_count is None:
        return result

    top_recommendations = result.get(
        "topRecommendations",
        [],
    )
    more_recommendations = result.get(
        "moreRecommendations",
        [],
    )

    if not isinstance(top_recommendations, list):
        top_recommendations = []

    if not isinstance(more_recommendations, list):
        more_recommendations = []

    remaining_count = requested_count

    limited_top = top_recommendations[:remaining_count]
    remaining_count -= len(limited_top)

    limited_more = more_recommendations[:remaining_count]

    limited_result = dict(result)
    limited_result["topRecommendations"] = limited_top
    limited_result["moreRecommendations"] = limited_more
    limited_result["count"] = len(limited_top) + len(limited_more)

    return limited_result
