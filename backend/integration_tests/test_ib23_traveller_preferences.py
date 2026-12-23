"""Verify IB23 with real Firebase Auth and Firestore emulators."""

import asyncio
import os
from unittest.mock import patch
from uuid import uuid4
from unittest import TestCase

from fastapi.testclient import TestClient
import httpx

from app.firebase import firestore_db
from app.main import app
from app.ml.attractions import load_ranker
from app.traveller_preference_store import reference, stage_learning
from google.cloud import firestore


class TravellerPreferenceIntegrationTests(TestCase):
    def setUp(self):
        self.auth = os.environ["FIREBASE_AUTH_EMULATOR_HOST"]
        self.firestore = os.environ["FIRESTORE_EMULATOR_HOST"]
        if not all(host.startswith("127.0.0.1:") for host in (self.auth, self.firestore)):
            raise RuntimeError("Use isolated localhost emulators.")
        if not firestore_db.project.startswith("demo-"):
            raise RuntimeError("Use a demo Firebase project.")
        self.api = TestClient(app)
        self.addCleanup(self.api.close)
        self.uid, self.owner = self.account()
        _, self.other = self.account()

    def account(self):
        url = f"http://{self.auth}/identitytoolkit.googleapis.com/v1/accounts:signUp?key=demo-key"
        response = httpx.post(url, json={
            "email": f"{uuid4().hex}@example.test", "password": uuid4().hex, "returnSecureToken": True,
        })
        response.raise_for_status()
        payload = response.json()
        return payload["localId"], {"Authorization": f"Bearer {payload['idToken']}"}

    def change(self, profile, **change):
        result = self.api.post("/traveller-preferences", headers=self.owner, json={
            "revision": profile["revision"], **change,
        })
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def test_fyp_authenticated_forecast(self):
        import time
        from firebase_admin import auth
        from app.ml import fyp
        from app.auth import get_current_user
        from fastapi.security import HTTPAuthorizationCredentials
        from app.traveller_preferences import collect_events
        from app.traveller_preference_store import read_preferences
        from app.conversation_models import TravelContext
        from app.conversation_recommendation_runner import generate_conversation_recommendations

        uid = "fyp-" + uuid4().hex
        email, password = uuid4().hex + "@example.test", uuid4().hex
        auth.create_user(uid=uid, email=email, password=password)
        auth.set_custom_user_claims(uid, {"tripLogicFyp": fyp.VERSION, "tripLogicFypUntil": int(time.time()) + 1800})
        token = httpx.post(
            f"http://{self.auth}/identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=demo-key",
            json={"email": email, "password": password, "returnSecureToken": True},
        ).raise_for_status().json()["idToken"]
        self.owner = {"Authorization": "Bearer " + token}
        claims = asyncio.run(get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)))
        self.assertTrue(fyp.authorized(claims))
        self.assertEqual(claims["uid"], uid)
        context = TravelContext(
            stage="confirmed", isConfirmed=True, useUsualPreferences=True,
            requestGroups=[{"id": "places", "kind": "attraction", "query": "attractions", "requestedCount": 15,
                            "searchLocation": {"displayName": "Colombo", "source": "searched",
                                               "latitude": 6.9106, "longitude": 79.8612,
                                               "countryCode": "LK", "verified": True}}],
        )

        def results(consent=True, demo=True):
            with patch.object(fyp, "predict", wraps=fyp.predict) as inference:
                groups = asyncio.run(generate_conversation_recommendations(
                    context.model_copy(update={"use_usual_preferences": consent}),
                    traveller_preferences=read_preferences(firestore_db, uid),
                    fyp_demo=demo and fyp.authorized(claims),
                ))
                result = groups[0]["result"]
                self.assertTrue(result["topRecommendations"])
                return inference.call_args, [c["id"] for c in result["topRecommendations"] + result["moreRecommendations"]]

        @firestore.transactional
        def record(transaction, card):
            events = collect_events("session", [("attraction", card["id"], "like", card)])
            update = stage_learning(transaction, firestore_db, uid, {}, events)
            if update:
                transaction.set(*update)
            return bool(update)

        path = "/traveller-preferences"
        cards = self.api.get("/places/search?query=museum&category_ids=museum&latitude=6.9271&longitude=79.8612",
                             headers=self.owner).json()["places"]
        self.assertTrue(record(firestore_db.transaction(), cards[0]))
        self.assertFalse(record(firestore_db.transaction(), cards[0]))
        self.assertIsNone(results()[0])
        self.assertTrue(record(firestore_db.transaction(), cards[1]))
        self.assertIsNone(results(False)[0])
        with TestClient(app) as client:
            profile = client.get(path, headers=self.owner).json()
            self.assertEqual(profile["learned"], {"museums": "like"})
            self.assertFalse(client.get(path, headers=self.other).json()["learned"])
        baseline_call, baseline = results(demo=False)
        self.assertIsNone(baseline_call)
        call, forecast = results()
        self.assertEqual(call.args, ("museums",))
        self.assertEqual(len(baseline), len(forecast))
        self.assertNotEqual(baseline, forecast)
        self.assertEqual(results()[1], forecast)
        self.assertEqual(results(demo=False)[1], baseline)
        edited = self.change(profile, action="setManual", facet="museums", value="avoid")
        self.assertIsNone(results()[0])
        changed = self.change(edited, action="setManual", facet="beaches", value="like")
        self.assertEqual(results()[0].args, ("beaches",))
        disabled = self.change(changed, action="setLearning", enabled=False)
        self.assertIsNone(results()[0])
        self.change(disabled, action="reset", confirmed=True)
        self.assertIsNone(results()[0])

    def test_owner_controls_old_account_and_other_users_see_only_their_own_data(self):
        path = "/traveller-preferences"
        self.assertEqual(self.api.get(path).status_code, 401)
        blank = self.api.get(path, headers=self.owner).json()
        self.assertEqual(blank["manual"], {})
        saved = self.change(blank, action="setManual", facet="museums", value="like")
        edited = self.change(saved, action="setManual", facet="museums", value="avoid")
        self.assertEqual(self.api.get(path, headers=self.owner).json()["manual"], {"museums": "avoid"})
        self.assertEqual(self.api.get(path, headers=self.other).json()["manual"], {})
        for headers in (self.owner, self.other):
            attempted_impersonation = self.api.post(path, headers=headers, json={
                "action": "setManual", "revision": "0", "uid": self.uid, "facet": "parks", "value": "like",
            })
            self.assertEqual(attempted_impersonation.status_code, 422)
        self.assertEqual(self.change(edited, action="removeManual", facet="museums")["manual"], {})

    def test_firestore_rejects_direct_client_reads_and_writes(self):
        reference(firestore_db, self.uid).set({"manual": {"museums": "like"}})
        base = f"http://{self.firestore}/v1/projects/{firestore_db.project}/databases/(default)/documents"
        path = f"{base}/users/{self.uid}/travelPreferences/current"
        for headers in (self.owner, self.other, {}):
            self.assertEqual(httpx.get(path, headers=headers).status_code, 403)
            self.assertEqual(httpx.patch(path, headers=headers, json={
                "fields": {"learningEnabled": {"booleanValue": False}},
            }).status_code, 403)
            self.assertEqual(httpx.delete(path, headers=headers).status_code, 403)
        valid = self.api.get("/traveller-preferences", headers=self.owner).json()
        self.assertEqual(valid["manual"], {"museums": "like"})

    @patch.dict(os.environ, TRIP_LOGIC_ML_EXPERIMENT="signed-v2")
    def test_open_places_after_authenticated_replay_and_manual_override(self):
        from app.open_places import search_places
        from app.recommendation_engine import _score_candidates
        from app.recommendation_models import RecommendationRequest
        from app.traveller_preferences import collect_events
        from copy import deepcopy

        async def places(category):
            return await search_places(latitude=6.9271, longitude=79.8612,
                                       category_ids=[category], radius=25000, limit=10)

        museums = asyncio.run(places("museum"))
        beaches = asyncio.run(places("beach"))
        self.assertGreaterEqual(len(museums), 3)
        self.assertTrue(beaches)
        path = "/traveller-preferences"

        @firestore.transactional
        def reject(transaction, card):
            events = collect_events("test", [("attraction", card["id"], "avoid", card)])
            update = stage_learning(transaction, firestore_db, self.uid, {}, events)
            if update:
                transaction.set(*update)
            return bool(update)

        def first(headers):
            with TestClient(app) as client:
                profile = client.get(path, headers=headers).json()
            request = RecommendationRequest.model_validate({
                "recommendationType": "attraction",
                "location": {"displayName": "Colombo", "countryCode": "LK", "latitude": 6.9271,
                             "longitude": 79.8612, "source": "selected"},
                "categories": [{"name": "attractions"}],
            })
            request.attach_usual_preferences({**profile["learned"], **profile["manual"]})
            cards = deepcopy([museums[2], beaches[0]])
            _score_candidates(request, cards)
            return cards[0]["id"]

        initial = first(self.other)
        self.assertTrue(reject(firestore_db.transaction(), museums[0]))
        self.assertFalse(reject(firestore_db.transaction(), museums[0]))
        self.assertEqual(first(self.owner), initial)
        self.assertTrue(reject(firestore_db.transaction(), museums[1]))
        self.assertEqual(first(self.owner), beaches[0]["id"])
        saved = self.api.get(path, headers=self.owner).json()
        self.assertEqual(saved["learned"], {"museums": "avoid"})
        self.change(saved, action="setManual", facet="museums", value="like")
        self.assertEqual(first(self.owner), museums[2]["id"])
        self.assertEqual(first(self.other), initial)

    def test_offline_direction_after_authenticated_reload_and_replay(self):
        # Independent test events only. No venue, provider or production input.
        model = load_ranker(enabled=True)
        path = "/traveller-preferences"

        @firestore.transactional
        def reject(transaction, identity):
            staged = stage_learning(transaction, firestore_db, self.uid, {},
                                    [("museums", "avoid", (identity,))])
            if staged:
                transaction.set(*staged)
            return staged is not None

        def delta(headers):
            with TestClient(app) as client:
                response = client.get(path, headers=headers)
            self.assertEqual(response.status_code, 200)
            data = response.json()
            choices = data["learned"] if data["learningEnabled"] else {}
            value = data["manual"].get("museums", choices.get("museums"))
            return model.preference_delta("Museums", value)

        self.assertTrue(reject(firestore_db.transaction(), "first"))
        self.assertFalse(reject(firestore_db.transaction(), "first"))
        self.assertEqual(delta(self.owner), 0)
        self.assertTrue(reject(firestore_db.transaction(), "second"))
        self.assertLess(delta(self.owner), 0)
        self.assertEqual(delta(self.other), 0)
        saved = self.api.get(path, headers=self.owner).json()
        manual = self.change(saved, action="setManual", facet="museums", value="like")
        self.assertGreater(delta(self.owner), 0)
        self.assertEqual(delta(self.other), 0)
        removed = self.change(manual, action="removeManual", facet="museums")
        self.assertLess(delta(self.owner), 0)
        paused = self.change(removed, action="setLearning", enabled=False)
        self.assertEqual(delta(self.owner), 0)
        self.change(paused, action="reset", confirmed=True)
        self.assertFalse(reject(firestore_db.transaction(), "stale"))
        self.assertEqual(delta(self.owner), 0)

    def test_reset_opt_out_and_chat_deletion_do_not_reuse_stale_learning(self):
        path = "/traveller-preferences"
        document = reference(firestore_db, self.uid)
        blank = self.api.get(path, headers=self.owner).json()
        self.change(blank, action="setManual", facet="parks", value="like")

        @firestore.transactional
        def learn(transaction, baseline, identity):
            changed = stage_learning(transaction, firestore_db, self.uid, baseline, [("museums", "like", (identity,))])
            if changed is not None:
                ref, state = changed
                transaction.set(ref, state)

        baseline = document.get().to_dict()
        learn(firestore_db.transaction(), baseline, "one")
        learn(firestore_db.transaction(), baseline, "two")
        full = self.api.get(path, headers=self.owner).json()
        self.assertEqual(full["learned"], {"museums": "like"})
        chat = firestore_db.document(f"users/{self.uid}/chats/ib23-delete-check")
        chat.set({"uid": self.uid, "title": "Disposable test"})
        deleted = self.api.post("/conversation/chats/ib23-delete-check/delete", headers=self.owner)
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(self.api.get(path, headers=self.owner).json()["learned"], full["learned"])

        paused = self.change(full, action="setLearning", enabled=False)
        unconfirmed = self.api.post(path, headers=self.owner, json={
            "action": "reset", "revision": paused["revision"], "confirmed": False,
        })
        self.assertEqual(unconfirmed.status_code, 422)
        cleared = self.change(paused, action="reset", confirmed=True)
        self.assertFalse(cleared["learningEnabled"])
        self.assertEqual((cleared["manual"], cleared["learned"]), ({}, {}))
        self.change(cleared, action="setLearning", enabled=True)
        learn(firestore_db.transaction(), baseline, "stale-after-reset")
        self.assertNotIn("learning", document.get().to_dict())
