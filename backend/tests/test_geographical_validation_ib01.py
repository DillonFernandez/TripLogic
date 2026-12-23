"""IB01 only: country evidence, location clarification and guarded dispatch."""
from __future__ import annotations

import copy
import json
import sys
import unittest
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import conversation_router as router, main, open_meteo
from app.auth import get_current_user
from app.conversation_context_patcher import apply_conversation_interpretation
from app.conversation_context_requirements import refresh_missing_fields
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_location_verifier import (
    LocationResolutionStatus, choose_location_candidate, resolve_location_results,
)
from app.conversation_models import ConversationDeviceLocation, TravelContext, TravelLocation
from app.conversation_store import ConversationState, _read_travel_context
from app.sri_lanka_boundary import _inside_ring, _polygons, is_supported_coordinate


def place(name="Kandy", lat=7.2906, lon=80.6337, **fields):
    return dict(name=name, displayName=name + ", Central Province", latitude=lat,
                longitude=lon, countryCode="LK", featureCode="PPLA", **fields)


def ella_results():
    return [
        dict(place("Ella", 6.8756, 81.0463), displayName="Ella, Badulla District",
             admin2="Badulla District", population=5000),
        dict(place("Ella", 6.2613, 80.1625), displayName="Ella, Galle District",
             admin2="Galle District", population=1),
    ]


def discovery(location="Ella"):
    return refresh_missing_fields(TravelContext.model_validate({
        "requestGroups": [{"id": "ib01-group", "kind": "attraction", "query": "temples",
            "preferences": ["temples"], "searchLocation": {"displayName": location, "source": "searched"}}],
    }))


class CountryEvidenceTests(unittest.TestCase):
    def test_known_inland_and_island_coordinates(self):
        for lat, lon in ((7.2906,80.6337),(6.9271,79.8612),(6.8756,81.0463),(9.518,79.686)):
            with self.subTest(lat=lat,lon=lon): self.assertTrue(is_supported_coordinate(lat,lon))

    def test_foreign_and_ocean_points_inside_the_old_rectangle_fail(self):
        for lat, lon in ((13.0827,80.2707),(51.507,-0.128),(7.0,79.0),(9.8,81.5),(5.9,79.6)):
            with self.subTest(lat=lat,lon=lon): self.assertFalse(is_supported_coordinate(lat,lon))

    def test_invalid_coordinates_and_boolean_values_fail(self):
        for lat, lon in ((True,80),(7,False),(float("nan"),80),(7,float("inf")),(91,80),(7,181),(None,80),("7",80)):
            with self.subTest(lat=lat,lon=lon): self.assertFalse(is_supported_coordinate(lat,lon))

    def test_whole_coastline_and_islets_are_supported(self):
        for polygon in _polygons():
            for lon, lat in polygon[0][::200]:
                with self.subTest(lat=lat, lon=lon): self.assertTrue(is_supported_coordinate(lat,lon))
        for lat, lon in ((7.2083,79.8358),(6.4788,79.9828),(8.7219,81.2036),(6.4636,79.9690),(6.0246,80.2194)):
            with self.subTest(lat=lat, lon=lon): self.assertTrue(is_supported_coordinate(lat,lon,uncertainty_metres=200))

    def test_india_open_sea_and_uncertain_gps_stay_unsupported(self):
        for lat, lon in ((9.152,79.445),(9.2876,79.3129),(9.10,79.62),(5.98,80.17),(6.9,79.7)):
            with self.subTest(lat=lat, lon=lon): self.assertFalse(is_supported_coordinate(lat,lon))
        self.assertFalse(is_supported_coordinate(7.2083,79.8358,uncertainty_metres=3000))

    def test_ring_holes_are_not_country_interiors(self):
        ring = [[0,0],[2,0],[2,2],[0,2],[0,0]]
        self.assertTrue(_inside_ring(1,1,ring))
        self.assertFalse(_inside_ring(3,1,ring))
        with patch("app.sri_lanka_boundary._polygons",return_value=([ring,[[.5,.5],[1.5,.5],[1.5,1.5],[.5,1.5],[.5,.5]]],)):
            self.assertFalse(is_supported_coordinate(1,1))

    def test_missing_boundary_data_fails_closed(self):
        with patch("app.sri_lanka_boundary._polygons",side_effect=OSError("missing")):
            self.assertFalse(is_supported_coordinate(7.29,80.63))

    def test_missing_country_and_false_lk_provider_claims_cannot_verify_names(self):
        for data in (dict(place(),countryCode=None),dict(place(),latitude=13.08,longitude=80.27)):
            result=resolve_location_results(query="Kandy",results=[data])
            self.assertEqual(result.status,LocationResolutionStatus.NOT_FOUND)

    def test_unique_corroborated_name_is_verified(self):
        result=resolve_location_results(query="Kandy",results=[place()])
        self.assertTrue(result.is_verified)
        self.assertEqual(result.location.country_code,"LK")

    def test_ranking_does_not_resolve_materially_distinct_matches(self):
        result=resolve_location_results(query="Ella",results=ella_results())
        self.assertEqual(result.status,LocationResolutionStatus.AMBIGUOUS)
        self.assertEqual(len(result.candidate_locations),2)
        self.assertIsNone(result.location)

    def test_duplicate_records_do_not_create_ambiguity(self):
        result=resolve_location_results(query="Kandy",results=[place(),place(lat=7.29061,lon=80.63371)])
        self.assertTrue(result.is_verified)

    def test_nearby_records_with_different_administration_are_not_merged(self):
        records=[dict(place(),admin2="One District"),dict(place(lat=7.29061),admin2="Other District")]
        result=resolve_location_results(query="Kandy",results=records)
        self.assertEqual(result.status,LocationResolutionStatus.AMBIGUOUS)
        self.assertEqual(len(result.candidates),2)
        self.assertNotEqual(result.candidates[0],result.candidates[1])

    def test_explicit_district_disambiguates_name(self):
        result=resolve_location_results(query="Ella, Galle",results=ella_results())
        self.assertTrue(result.is_verified)
        self.assertEqual(result.location.admin2,"Galle District")

    def test_saved_candidates_support_only_explicit_unique_choices(self):
        result=resolve_location_results(query="Ella",results=ella_results())
        location=TravelLocation(displayName="Ella",source="searched",verificationCandidates=list(result.candidate_locations))
        for reply in ("second","Use the second one please","Galle District","Ella, Galle District"):
            with self.subTest(reply=reply):
                self.assertEqual(choose_location_candidate(location,reply).admin2,"Galle District")
        for reply in ("yes","Ella","not the second","first or second","maybe Galle","third"):
            with self.subTest(reply=reply): self.assertIsNone(choose_location_candidate(location,reply))

    def test_gps_patch_requires_country_membership_without_changing_coordinates(self):
        interpretation=ConversationInterpretation.model_validate({"action":"continueCurrentRequest",
            "contextPatch":{"startingLocation":{"operation":"set","source":"current"}}})
        for lat,lon,expected in ((7.2906,80.6337,True),(7.0,79.0,False),(13.08,80.27,False)):
            c=apply_conversation_interpretation(current_context=TravelContext(),interpretation=interpretation,
                traveller_message="Use GPS",device_location=ConversationDeviceLocation(latitude=lat,longitude=lon,capturedAt=datetime.now(timezone.utc)))
            self.assertEqual(c.starting_location.verified,expected)
            self.assertEqual((c.starting_location.latitude,c.starting_location.longitude),(lat,lon))

    def test_device_payload_rejects_invalid_numeric_values(self):
        for value in (True,float("nan"),float("inf"),91,"7.29"):
            with self.subTest(value=value),self.assertRaises(ValidationError):
                ConversationDeviceLocation(latitude=value,longitude=80.63,capturedAt=datetime.now(timezone.utc))

    def test_gps_accuracy_cannot_cross_country_boundary(self):
        interpretation=ConversationInterpretation.model_validate({"action":"continueCurrentRequest",
            "contextPatch":{"startingLocation":{"operation":"set","source":"current"}}})
        c=apply_conversation_interpretation(current_context=TravelContext(),interpretation=interpretation,
            traveller_message="Use GPS",device_location=ConversationDeviceLocation(latitude=6.9271,longitude=79.8612,
            capturedAt=datetime.now(timezone.utc),accuracyMetres=10000))
        self.assertFalse(c.starting_location.verified)


class CoordinateEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        main.app.dependency_overrides[get_current_user]=lambda:{"uid":"ib01-synthetic"}
        self.addCleanup(main.app.dependency_overrides.clear)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.providers={name:AsyncMock(return_value=[] if name=="search_places" else {}) for name in
            ("search_places","get_route_matrix","generate_recommendations")}
        stack=ExitStack(); self.addCleanup(stack.close)
        for name,provider in self.providers.items():stack.enter_context(patch.object(main,name,provider))

    async def endpoints(self,lat,lon):
        return [
            await self.client.get("/places/search",params={"query":"temples","latitude":lat,"longitude":lon}),
            await self.client.post("/routes/matrix",json={"locations":[{"latitude":7.29,"longitude":80.63},{"latitude":lat,"longitude":lon}],"travelMode":"driving"}),
            await self.client.post("/recommendations/generate",json={"recommendationType":"hotel",
                "location":{"displayName":"Test location","latitude":lat,"longitude":lon,"source":"current"},
                "categories":[{"name":"temples"}],"travelPartner":"soloTraveller","travelMode":"driving"}),
        ]

    async def test_all_coordinate_endpoints_block_foreign_or_offshore_before_providers(self):
        for lat,lon in ((13.08,80.27),(7.0,79.0)):
            for response in await self.endpoints(lat,lon):
                self.assertEqual(response.status_code,422,response.text)
                self.assertIn("coordinates could not be verified inside Sri Lanka",response.text)
        for provider in self.providers.values():provider.assert_not_awaited()

    async def test_all_coordinate_endpoints_allow_verified_interior(self):
        for response in await self.endpoints(7.2906,80.6337):self.assertEqual(response.status_code,200,response.text)
        for provider in self.providers.values():provider.assert_awaited_once()

    async def test_route_payload_boolean_and_out_of_range_rejected(self):
        for value in (True,91):
            response=await self.client.post("/routes/matrix",json={"locations":[{"latitude":value,"longitude":80.63},{"latitude":7.29,"longitude":80.63}],"travelMode":"driving"})
            self.assertEqual(response.status_code,422)
        self.providers["get_route_matrix"].assert_not_awaited()

    async def test_nonfinite_route_and_gps_json_returns_validation_error(self):
        payload='{"locations":[{"latitude":1e999,"longitude":80.63},{"latitude":7.29,"longitude":80.63}],"travelMode":"driving"}'
        response=await self.client.post("/routes/matrix",content=payload,headers={"Content-Type":"application/json"})
        self.assertEqual(response.status_code,422)
        self.providers["get_route_matrix"].assert_not_awaited()
        payload=json.dumps({"operation":"sendMessage","requestId":"ib01-invalid","chatId":"ib01-chat",
            "turnId":"ib01-turn","travellerMessageId":"ib01-msg","text":"use GPS",
            "travellerMessageSequence":2,"clientCreatedAt":datetime.now(timezone.utc).isoformat(),
            "deviceLocation":{"latitude":float("inf"),"longitude":80.63,"capturedAt":datetime.now(timezone.utc).isoformat()}})
        response=await self.client.post("/conversation/turn",content=payload,headers={"Content-Type":"application/json"})
        self.assertEqual(response.status_code,422,response.text)

    async def test_location_search_filters_false_provider_country_evidence(self):
        payload={"results":[{"name":"Kandy","latitude":7.29,"longitude":80.63,"country_code":"LK"},
            {"name":"Foreign","latitude":13.08,"longitude":80.27,"country_code":"LK"},
            {"name":"Unknown","latitude":7.29,"longitude":80.63}]}
        real=httpx.AsyncClient
        def client(**kwargs): return real(**{**kwargs,"transport":httpx.MockTransport(lambda r:httpx.Response(200,json=payload))})
        with patch.object(open_meteo.httpx,"AsyncClient",side_effect=client):
            response=await self.client.get("/locations/search",params={"query":"Kandy"})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["count"],1)


class LocationConversationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.context=discovery(); self.calls=0; self.saved=None
        self.interpreter=SimpleNamespace(interpret=AsyncMock(return_value=ConversationInterpretation(action="continueCurrentRequest")))
        self.resolver=AsyncMock(side_effect=lambda query:resolve_location_results(query=query,results=ella_results()))
        self.runner=AsyncMock(return_value=[]);self.builder=AsyncMock(side_effect=AssertionError("No itinerary dispatch"))
        stack=ExitStack();self.addCleanup(stack.close)
        for name,value in (("get_processed_response",Mock(return_value=None)),("load_conversation_state",Mock(side_effect=self.load)),
            ("validate_traveller_message",Mock()),("persist_conversation_response",Mock(side_effect=self.save)),
            ("load_recommendation_pages", Mock(return_value=None)),
            ("persist_conversation_failure", Mock()),
            ("get_conversation_interpreter",Mock(return_value=self.interpreter)),("resolve_sri_lankan_location",self.resolver),
            ("generate_conversation_recommendations",self.runner),("build_conversation_itinerary",self.builder)):
            stack.enter_context(patch.object(router,name,value))
        main.app.dependency_overrides[get_current_user]=lambda:{"uid":"ib01-synthetic"}
        self.addCleanup(main.app.dependency_overrides.clear)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    def load(self,*,uid,request):
        return ConversationState(uid=uid,chat_id="ib01-chat",chat_reference=Mock(),chat_data={},
            context_revision=self.context.revision,context=self.context,recent_messages=())

    def save(self,*,state,request,response):
        self.saved=json.loads(response.context.model_dump_json(by_alias=True))
        self.context=_read_travel_context({"travelContext":copy.deepcopy(self.saved)},context_revision=response.context_revision)
        return response

    async def turn(self,text,**fields):
        self.calls+=1
        request=dict(operation="sendMessage",requestId=f"ib01-request-{self.calls}",chatId="ib01-chat",turnId=f"ib01-turn-{self.calls}",
            travellerMessageId=f"ib01-msg-{self.calls}",text=text,travellerMessageSequence=self.calls*2,
            clientCreatedAt=datetime.now(timezone.utc).isoformat(),expectedContextRevision=self.context.revision)
        if "deviceLocation" in fields:
            fields["deviceLocation"]["capturedAt"]=datetime.now(timezone.utc).isoformat()
        response=await self.client.post("/conversation/turn",json={**request,**fields})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    async def test_ambiguity_is_saved_and_choice_applies_after_store_reload(self):
        first=await self.turn("temples in Ella")
        self.assertEqual(first["nextAction"],"askQuestion")
        self.assertIn("1.",first["assistantMessages"][0]["text"])
        self.assertEqual(len(self.saved["requestGroups"][0]["searchLocation"]["verificationCandidates"]),2)
        self.assertFalse(self.context.is_ready_for_confirmation)
        second=await self.turn("the second one")
        location=self.context.request_groups[0].search_location
        self.assertEqual(location.admin2,"Galle District")
        self.assertTrue(location.is_route_ready)
        self.assertFalse(location.verification_candidates)
        self.assertEqual(second["nextAction"],"requestConfirmation")
        self.resolver.assert_awaited_once()
        self.runner.assert_not_awaited()
        self.assertEqual(self.context.request_groups[0].preferences,["temples"])
        self.assertEqual(self.context.request_groups[0].id,"ib01-group")

    async def test_ambiguous_acceptance_or_itinerary_cannot_dispatch(self):
        await self.turn("Ella")
        for text,action in (("yes","confirmSummary"),("make the itinerary","requestItinerary"),("maybe the first","continueCurrentRequest")):
            self.interpreter.interpret.return_value=ConversationInterpretation(action=action)
            result=await self.turn(text)
            self.assertFalse(result["metadata"]["externalApisCalled"])
            self.assertFalse(self.context.is_confirmed)
        self.runner.assert_not_awaited();self.builder.assert_not_awaited()
        self.resolver.assert_awaited_once()

    async def test_explicit_choice_requires_summary_then_new_acceptance(self):
        await self.turn("Ella")
        await self.turn("Badulla District")
        self.assertEqual(self.context.stage.value,"awaitingConfirmation")
        self.runner.assert_not_awaited()
        accepted=await self.turn("yes")
        self.assertTrue(accepted["context"]["isConfirmed"])
        self.runner.assert_awaited_once()

    async def test_unambiguous_saved_location_is_not_queried_again(self):
        self.context=discovery("Kandy")
        self.resolver.side_effect=lambda query:resolve_location_results(query=query,results=[place()])
        await self.turn("Kandy")
        await self.turn("keep those details")
        self.resolver.assert_awaited_once()

    async def test_foreign_supplied_gps_stays_unverified_and_blocks_dispatch(self):
        self.interpreter.interpret.return_value=ConversationInterpretation.model_validate({"action":"requestItinerary",
            "contextPatch":{"startingLocation":{"operation":"set","source":"current"}}})
        result=await self.turn("use my GPS",deviceLocation={"latitude":13.08,"longitude":80.27})
        self.assertFalse(result["context"]["startingLocation"]["verified"])
        self.assertFalse(result["metadata"]["externalApisCalled"])
        self.runner.assert_not_awaited();self.builder.assert_not_awaited()

    async def test_valid_supplied_gps_is_exact_and_saved(self):
        self.interpreter.interpret.return_value=ConversationInterpretation.model_validate({"action":"continueCurrentRequest",
            "contextPatch":{"startingLocation":{"operation":"set","source":"current"}}})
        result=await self.turn("use my GPS",deviceLocation={"latitude":7.2906,"longitude":80.6337})
        location=result["context"]["startingLocation"]
        self.assertTrue(location["verified"])
        self.assertEqual((location["latitude"],location["longitude"]),(7.2906,80.6337))
        self.assertEqual(self.saved["startingLocation"]["countryCode"],"LK")

    async def test_unverified_unused_role_still_prevents_confirmation(self):
        self.context=discovery("Kandy")
        data=self.context.model_dump(mode="python")
        data["starting_location"]={"displayName":"Foreign GPS","source":"current","latitude":7.0,"longitude":79.0,"verified":False}
        self.context=TravelContext.model_validate(data)
        self.resolver.side_effect=lambda query:resolve_location_results(query=query,results=[place()])
        await self.turn("yes")
        self.assertFalse(self.context.is_ready_for_confirmation)
        self.runner.assert_not_awaited()


if __name__=="__main__":unittest.main()
