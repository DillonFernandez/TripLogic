"""Marks a reviewed trip as confirmed by the traveller."""

from __future__ import annotations

from app.conversation_models import (
    TravelContext,
    TravelContextStage,
)
from app.conversation_trip_window import window_problem


# Marks the trip as confirmed. Dates are checked again, because time may have passed since the
# summary was shown.
def confirm_travel_context(
    context: TravelContext,
) -> TravelContext:
    problem = window_problem(context.model_dump(mode="python"))
    if problem is not None:
        raise ValueError(problem)
    if context.stage is not TravelContextStage.AWAITING_CONFIRMATION:
        raise ValueError("The travel context is not awaiting confirmation.")

    if not context.is_ready_for_confirmation:
        raise ValueError("The travel context is not ready for confirmation.")

    context_data = context.model_dump(
        mode="python",
    )

    context_data["stage"] = TravelContextStage.CONFIRMED
    context_data["is_confirmed"] = True

    return TravelContext.model_validate(context_data)
