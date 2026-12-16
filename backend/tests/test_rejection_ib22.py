"""IB22 group rejection against a saved recommendation pool."""

from unittest import TestCase

from app.conversation_models import TravelContext
from app.conversation_recommendation_pages import new_state, next_page, rejection_target
from test_recommendation_pages_ib08 import group, ranked


class RejectionTests(TestCase):
    def setUp(self):
        self.context = TravelContext(requestGroups=[
            group("r", "seafood restaurants", "restaurant"), group("t", "temples"),
        ])
        self.groups = [ranked("r", "seafood restaurants", "restaurant", count=5), ranked("t", "temples")]
        self.state = new_state(self.context, "original", self.groups)

    def test_passive_view_and_regular_paging_do_not_record_rejection(self):
        for text in ("I looked at these", "Show more restaurants", "Do I like these?"):
            self.assertIsNone(rejection_target(text, ()))
        _, _, state = next_page("restaurants", self.context, self.state, self.groups)
        self.assertNotIn("rejectedResults", state)

    def test_restaurant_rejection_excludes_only_the_displayed_restaurants(self):
        target = rejection_target("None of these restaurants suit me.", ())
        text, [page], updated = next_page(target, self.context, self.state, self.groups, rejection=True)
        self.assertIn("recorded", text)
        self.assertEqual(updated["rejectedResults"], {"r": ["r-1", "r-2", "r-3"]})
        self.assertEqual(updated["cursors"], {"r": 5, "t": 3})
        self.assertEqual([p["id"] for p in page["result"]["topRecommendations"]], ["r-4", "r-5"])
        self.assertEqual(self.state["cursors"], {"r": 3, "t": 3})

    def test_ambiguous_rejection_is_deferred_until_group_reply(self):
        target = rejection_target("I do not like these.", ())
        text, pages, updated = next_page(target, self.context, self.state, self.groups, rejection=True)
        self.assertFalse(pages)
        self.assertIsNone(updated)
        resolved = rejection_target("Temples", ("Assistant: " + text,))
        _, _, state = next_page(resolved, self.context, self.state, self.groups, rejection=True)
        self.assertEqual(set(state["rejectedResults"]), {"t"})

    def test_exhaustion_asks_what_to_change_and_does_not_duplicate_feedback(self):
        _, _, two_shown = next_page("restaurants", self.context, self.state, self.groups)
        text, _, exhausted = next_page("restaurants", self.context, two_shown, self.groups, rejection=True)
        self.assertIn("What should change", text)
        self.assertEqual(exhausted["rejectedResults"]["r"], ["r-4", "r-5"])
        _, _, unchanged = next_page("restaurants", self.context, exhausted, self.groups, rejection=True)
        self.assertIsNone(unchanged)
