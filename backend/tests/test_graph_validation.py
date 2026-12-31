import unittest

from services.graph_validation import (
    break_prerequisite_cycles,
    filter_new_relations_without_cycles,
    would_create_prerequisite_cycle,
)


class GraphValidationTests(unittest.TestCase):
    def test_breaks_multi_node_prerequisite_cycle(self):
        relations = [
            {"source": "a", "target": "b", "relType": "PREREQUISITE"},
            {"source": "b", "target": "c", "relType": "PREREQUISITE"},
            {"source": "c", "target": "a", "relType": "PREREQUISITE"},
        ]
        kept, removed = break_prerequisite_cycles(relations)
        self.assertEqual(len(kept), 2)
        self.assertEqual([(e["source"], e["target"]) for e in removed], [("c", "a")])
        for edge in removed:
            self.assertFalse(edge in kept)

    def test_non_prerequisite_cycles_are_preserved(self):
        relations = [
            {"source": "a", "target": "b", "relation": "RELATED"},
            {"source": "b", "target": "a", "relation": "RELATED"},
        ]
        kept, removed = break_prerequisite_cycles(relations)
        self.assertEqual(kept, relations)
        self.assertEqual(removed, [])

    def test_teacher_edit_is_rejected_before_cycle_is_saved(self):
        existing = [
            {"source": "a", "target": "b", "relation": "PREREQUISITE"},
            {"source": "b", "target": "c", "relation": "PREREQUISITE"},
        ]
        self.assertTrue(would_create_prerequisite_cycle(existing, "c", "a"))
        self.assertFalse(would_create_prerequisite_cycle(existing, "a", "c"))

    def test_generated_merge_filters_only_new_cycle_edge(self):
        existing = [{"source": "a", "target": "b", "relation": "PREREQUISITE"}]
        generated = [
            {"source": "b", "target": "c", "relType": "PREREQUISITE"},
            {"source": "c", "target": "a", "relType": "PREREQUISITE"},
            {"source": "c", "target": "b", "relType": "RELATED"},
        ]
        accepted, rejected = filter_new_relations_without_cycles(existing, generated)
        self.assertEqual(len(accepted), 2)
        self.assertEqual([(e["source"], e["target"]) for e in rejected], [("c", "a")])


if __name__ == "__main__":
    unittest.main()
