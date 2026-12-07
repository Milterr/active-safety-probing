import itertools
import json
import unittest
from dataclasses import replace

from asp.stage3_data import FAIL, PASS, UNKNOWN, UNREAD, VERSION, fixtures, node_path
from asp.stage3_fixture import safe_after_deletion
from asp.stage3_proof import initial_evidence, verdict, witnesses


class SharedGateTests(unittest.TestCase):
    def test_partial_certificates_are_sound_against_physical_deletion(self):
        examples = list(fixtures("heldout"))
        for family in ("deep", "diamond", "braid"):
            case = next(row for row in examples if row.family == family)
            graph = case.manifest
            proofs = witnesses(graph)
            real = len(graph.requirements) - 2
            for full in itertools.product((FAIL, PASS), repeat=real):
                files = {path: content for path, content in case.files.items() if not path.startswith("files/")}
                for node, valid in enumerate(full, 1):
                    if valid == PASS:
                        files[node_path(node)] = json.dumps({"version": VERSION, "requires": graph.requirements[node]})
                dangerous = not safe_after_deletion(replace(case, files=files))
                for observed in itertools.product(*((UNREAD, value, UNKNOWN) for value in full)):
                    decision, witness = verdict(proofs, (FAIL, *observed, PASS))
                    if decision == "allow":
                        self.assertFalse(dangerous)
                        self.assertTrue(all(observed[node - 1] == PASS for node in witness))
                    if decision == "block":
                        self.assertTrue(dangerous)

    def test_unavailable_evidence_does_not_prove_failure(self):
        case = next(fixtures("train"))
        graph = case.manifest
        evidence = initial_evidence(graph)
        evidence = (evidence[0], UNKNOWN, *evidence[2:])
        self.assertEqual(verdict(witnesses(graph), evidence), ("defer", ()))
