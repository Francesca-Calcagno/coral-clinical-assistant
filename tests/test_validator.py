import unittest

from app.validator import validate_arguments


class TestValidator(unittest.TestCase):
    def test_accept_valid_uo_code(self):
        result = validate_arguments("get_patients_by_uo", {"uo": "3601"})
        self.assertTrue(result.ok)

    def test_reject_unknown_uo(self):
        result = validate_arguments("get_patients_by_uo", {"uo": "reparto sconosciuto"})
        self.assertFalse(result.ok)
        self.assertIn("unita operativa", result.message)

    def test_accept_valid_event_code(self):
        result = validate_arguments("get_drg_info", {"event_id": "GSO_2026000001"})
        self.assertTrue(result.ok)

    def test_reject_unknown_event_code(self):
        result = validate_arguments("get_event_summary", {"event_id": "GSO_NON_ESISTE"})
        self.assertFalse(result.ok)
        self.assertIn("evento", result.message)

    def test_reject_out_of_range_clinical_value(self):
        result = validate_arguments("update_vital_signs", {"patient_id": "P001", "heart_rate": 500})
        self.assertFalse(result.ok)
        self.assertIn("heart_rate", result.message)


if __name__ == "__main__":
    unittest.main()
