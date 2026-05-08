import unittest

from app.patient_identity import resolve_patient_reference


class TestPatientIdentity(unittest.TestCase):
    def test_first_name_only_requires_clarification(self):
        result = resolve_patient_reference("Come sta Mario")

        self.assertTrue(result.needs_clarification)
        self.assertIn("solo il nome", result.message)

    def test_lowercase_full_name_resolves_patient(self):
        result = resolve_patient_reference("come sta mario rossi")

        self.assertTrue(result.resolved)
        self.assertEqual(result.identifier, "P001")

    def test_uppercase_full_name_resolves_patient(self):
        result = resolve_patient_reference("COME STA MARIO ROSSI?")

        self.assertTrue(result.resolved)
        self.assertEqual(result.identifier, "P001")

    def test_spaces_and_punctuation_full_name_resolves_patient(self):
        result = resolve_patient_reference("  come sta   Mario Rossi? ")

        self.assertTrue(result.resolved)
        self.assertEqual(result.identifier, "P001")

    def test_patient_identifier_is_preferred(self):
        result = resolve_patient_reference("Mostrami lo stato di PAT-001")

        self.assertTrue(result.resolved)
        self.assertEqual(result.identifier, "PAT-001")
        self.assertEqual(result.identifier_type, "patient.id")

    def test_event_identifier_is_preferred(self):
        result = resolve_patient_reference("Riepilogo evento GSO_2026000001")

        self.assertTrue(result.resolved)
        self.assertEqual(result.identifier, "GSO_2026000001")
        self.assertEqual(result.identifier_type, "eventCode")

    def test_multiple_full_name_matches_require_clarification(self):
        records = [
            {
                "content": {
                    "patient": {"internalId": "P001", "name": "Mario", "surname": "Rossi", "birthDate": "1958-03-15"},
                    "event": {"patientId": "P001", "eventId": "EVT-1", "eventCode": "GSO_1"},
                }
            },
            {
                "content": {
                    "patient": {"internalId": "P009", "name": "Mario", "surname": "Rossi", "birthDate": "1970-01-01"},
                    "event": {"patientId": "P009", "eventId": "EVT-9", "eventCode": "GSO_9"},
                }
            },
        ]

        result = resolve_patient_reference("come sta mario rossi", records=records)

        self.assertTrue(result.needs_clarification)
        self.assertEqual(len(result.matches), 2)
        self.assertIn("patient_id", result.message)


if __name__ == "__main__":
    unittest.main()
