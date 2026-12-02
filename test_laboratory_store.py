"""Isolated workbook tests for the laboratory workflow."""

from __future__ import annotations

import tempfile
import unittest
import base64
import struct
import zlib
from datetime import date, datetime, time
from pathlib import Path
from unittest.mock import patch

import lab_store
import settings_store


class LaboratoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_path = lab_store.EXCEL_FILE
        lab_store.EXCEL_FILE = Path(self.temp_dir.name) / "hospital_lab_management.xlsx"
        config_dir = Path(self.temp_dir.name) / "config"
        self.settings_patches = [
            patch.object(settings_store, "CONFIG_DIR", config_dir),
            patch.object(settings_store, "SETTINGS_FILE", config_dir / "settings.json"),
            patch.object(settings_store, "AUDIT_FILE", config_dir / "settings_audit.json"),
            patch.object(settings_store, "NOTIFICATION_STATE_FILE", config_dir / "notification_state.json"),
        ]
        for mocked in self.settings_patches:
            mocked.start()
            self.addCleanup(mocked.stop)
        settings_store.initialize_settings()
        self.staff = {
            "D1": {"Staff_ID": "D1", "Full_Name": "Dr Demo", "Role": "Doctor", "Employment_Status": "Active", "Department": "Medicine"},
            "D2": {"Staff_ID": "D2", "Full_Name": "Dr Verifier", "Role": "Doctor", "Employment_Status": "Active", "Department": "Medicine"},
            "T1": {"Staff_ID": "T1", "Full_Name": "Tech Demo", "Role": "Lab Technician", "Employment_Status": "Active", "Department": "Laboratory"},
            "A1": {"Staff_ID": "A1", "Full_Name": "Admin Demo", "Role": "Administrator", "Employment_Status": "Active", "Department": "Administration"},
            "R1": {"Staff_ID": "R1", "Full_Name": "Desk Demo", "Role": "Receptionist", "Employment_Status": "Active", "Department": "Front Desk"},
        }
        today = date.today()
        self.patches = [
            patch.object(lab_store.patient_store, "get_patient", side_effect=lambda key: ({"Patient_ID": "P1", "Full_Name": "Fictional Patient"} if key == "P1" else None)),
            patch.object(lab_store.staff_store, "get_staff", side_effect=lambda key: self.staff.get(key)),
            patch.object(lab_store.staff_store, "list_staff", return_value=list(self.staff.values())),
            patch.object(lab_store.staff_store, "list_shifts", return_value=[{
                "Shift_ID": "SH1", "Shift_Name": "All day test", "Start_Time": time(0, 0),
                "End_Time": time(0, 0), "Crosses_Midnight": "Yes", "Shift_Status": "Active",
            }]),
            patch.object(lab_store.staff_store, "list_duty_assignments", return_value=[{
                "Assignment_ID": "AS1", "Staff_ID": "T1", "Duty_Date": today,
                "Shift_ID": "SH1", "Assignment_Status": "Assigned",
            }]),
            patch.object(lab_store.appointment_store, "get_appointment", return_value=None),
        ]
        for mocked in self.patches:
            mocked.start()
            self.addCleanup(mocked.stop)
        self.addCleanup(self.temp_dir.cleanup)
        self.addCleanup(setattr, lab_store, "EXCEL_FILE", self.original_path)
        lab_store.initialize_store()

    def create_glucose_request(self):
        return lab_store.create_request({
            "Patient_ID": "P1",
            "Referring_Doctor_ID": "D1",
            "Test_IDs": ["GLUCOSE"],
            "Priority": "Routine",
            "Requested_By": "R1",
        })

    def collect_and_start(self, request):
        collected = lab_store.collect_samples(
            request["Lab_Request_ID"], collected_by="A1", assigned_technician_id="T1",
        )
        self.assertEqual(collected["Status"], "Sample Collected")
        started = lab_store.start_processing(request["Lab_Request_ID"], technician_id="T1")
        self.assertEqual(started["Status"], "In Progress")
        return started

    def enter_glucose(self, request, value="88"):
        return lab_store.enter_results(request["Lab_Request_ID"], entered_by="A1", results=[{
            "Test_ID": "GLUCOSE", "Parameter_ID": "PAR-0004", "Result_Value": value,
            "Observation": "Fictional test data",
        }])

    def verify_and_release(self, request):
        verified = lab_store.verify_results(request["Lab_Request_ID"], verified_by="D2", verification_note="Checked fictional data")
        self.assertEqual(verified["Status"], "Verified")
        return lab_store.release_report(request["Lab_Request_ID"], released_by="D1")

    def test_initializes_six_sheets_and_seeded_demo_catalogue(self):
        from openpyxl import load_workbook

        path = lab_store.initialize_store()
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            self.assertEqual(workbook.sheetnames, [
                "Test Catalogue", "Test Parameters", "Test Requests", "Samples", "Test Results", "Audit History",
            ])
            seeded = lab_store.list_catalogue()
            self.assertEqual(len(seeded), 10)
            self.assertTrue(all(test["Demo_Data"] for test in seeded))
            self.assertTrue(all(parameter["Demo_Data"] for test in seeded for parameter in test["Parameters"]))
        finally:
            workbook.close()

    def test_invalid_patient_and_duplicate_test_request_validation(self):
        with self.assertRaisesRegex(ValueError, "Unknown Patient_ID"):
            lab_store.create_request({"Patient_ID": "BAD", "Referring_Doctor_ID": "D1", "Test_IDs": ["GLUCOSE"]})
        with self.assertRaisesRegex(ValueError, "Duplicate tests"):
            lab_store.create_request({"Patient_ID": "P1", "Referring_Doctor_ID": "D1", "Test_IDs": ["GLUCOSE", "GLUCOSE"]})

    def test_complete_request_to_released_pdf_and_high_low_flags(self):
        request = self.create_glucose_request()
        self.assertTrue(request["Lab_Request_ID"].startswith("LAB-"))
        self.collect_and_start(request)
        entered = self.enter_glucose(request, "140")
        self.assertEqual(entered["Status"], "Results Entered")
        self.assertEqual(entered["Results"][0]["Flag"], "High")
        released = self.verify_and_release(request)
        self.assertEqual(released["Status"], "Report Released")
        pdf = lab_store.get_report_pdf(request["Lab_Request_ID"])
        self.assertTrue(pdf.startswith(b"%PDF-1.4"))
        self.assertIn(b"DEMONSTRATION DATA", pdf)
        self.assertIn(b"140", pdf)
        with self.assertRaisesRegex(ValueError, "(?i)released"):
            lab_store.collect_samples(request["Lab_Request_ID"], collected_by="A1", assigned_technician_id="T1")

    def test_report_settings_can_allow_unverified_release_and_brand_the_pdf(self):
        def png_chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

        png = (b"\x89PNG\r\n\x1a\n" +
               png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) +
               png_chunk(b"IDAT", zlib.compress(b"\x00\xff\x10\x20")) +
               png_chunk(b"IEND", b""))
        logo_data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        settings_store.save_settings({
            "general": {"hospitalName": "North Star Hospital", "address": "42 Cedar Road",
                        "email": "care@example.org", "contactNumber": "+91 90000 11111",
                        "logoDataUrl": logo_data_url},
            "laboratory": {"reportHeader": "APPROVED LAB RESULTS", "reportFooter": "Contact the laboratory for questions.",
                           "requireVerification": False},
        })
        request = self.create_glucose_request()
        self.collect_and_start(request)
        self.enter_glucose(request)
        released = lab_store.release_report(request["Lab_Request_ID"], released_by="D1")
        self.assertEqual(released["Status"], "Report Released")
        self.assertFalse(released["Verified_By"])
        report = lab_store.get_report_pdf(request["Lab_Request_ID"])
        self.assertIn(b"North Star Hospital", report)
        self.assertIn(b"APPROVED LAB RESULTS", report)
        self.assertIn(b"42 Cedar Road", report)
        self.assertIn(b"care@example.org", report)
        self.assertIn(b"Contact the laboratory for questions.", report)
        self.assertIn(b"/Subtype /Image", report)
        self.assertIn(b"/HospitalLogo Do", report)

    def test_numeric_low_and_within_range_flags(self):
        for value, expected in (("68", "Low"), ("99", "Within Range")):
            request = self.create_glucose_request()
            self.collect_and_start(request)
            result = self.enter_glucose(request, value)
            self.assertEqual(result["Results"][0]["Flag"], expected)

    def test_missing_and_duplicate_result_parameters_are_rejected(self):
        request = self.create_glucose_request()
        self.collect_and_start(request)
        with self.assertRaisesRegex(ValueError, "Missing required parameters"):
            lab_store.enter_results(request["Lab_Request_ID"], entered_by="A1", results=[])
        duplicate = [
            {"Test_ID": "GLUCOSE", "Parameter_ID": "PAR-0004", "Result_Value": "87"},
            {"Test_ID": "GLUCOSE", "Parameter_ID": "PAR-0004", "Result_Value": "88"},
        ]
        with self.assertRaisesRegex(ValueError, "Duplicate result entries"):
            lab_store.enter_results(request["Lab_Request_ID"], entered_by="A1", results=duplicate)

    def test_rejected_sample_requires_recollection_and_tracks_parent_sample(self):
        request = self.create_glucose_request()
        collected = lab_store.collect_samples(request["Lab_Request_ID"], collected_by="A1", assigned_technician_id="T1")
        original = collected["Samples"][0]
        rejected = lab_store.reject_sample(original["Sample_ID"], rejected_by="A1", reason="Insufficient sample volume")
        self.assertEqual(rejected["Status"], "Recollection Required")
        self.assertEqual(rejected["Samples"][0]["Sample_Status"], "Sample Rejected")
        recollected = lab_store.collect_samples(request["Lab_Request_ID"], collected_by="A1", assigned_technician_id="T1")
        self.assertEqual(len(recollected["Samples"]), 2)
        self.assertEqual(recollected["Samples"][1]["Recollection_Of"], original["Sample_ID"])

    def test_sample_rejection_is_blocked_after_processing_starts(self):
        request = self.create_glucose_request()
        collected = self.collect_and_start(request)
        sample_id = collected["Samples"][0]["Sample_ID"]
        with self.assertRaisesRegex(ValueError, "after processing"):
            lab_store.reject_sample(sample_id, rejected_by="A1", reason="Late rejection attempt")

    def test_invalid_transitions_and_release_before_verification_are_rejected(self):
        request = self.create_glucose_request()
        with self.assertRaisesRegex(ValueError, "only after verification"):
            lab_store.release_report(request["Lab_Request_ID"], released_by="D1")
        with self.assertRaisesRegex(ValueError, "collected samples"):
            lab_store.start_processing(request["Lab_Request_ID"], technician_id="T1")
        with self.assertRaisesRegex(ValueError, "permitted role"):
            lab_store.release_report(request["Lab_Request_ID"], released_by="T1")

    def test_result_verification_requires_an_independent_staff_member(self):
        request = self.create_glucose_request()
        self.collect_and_start(request)
        self.enter_glucose(request)
        with self.assertRaisesRegex(ValueError, "different staff member"):
            lab_store.verify_results(request["Lab_Request_ID"], verified_by="A1")

    def test_released_result_correction_amends_report_and_requires_reverification(self):
        request = self.create_glucose_request()
        self.collect_and_start(request)
        self.enter_glucose(request, "88")
        self.verify_and_release(request)
        old_result = lab_store.get_request(request["Lab_Request_ID"])["Results"][0]
        amended = lab_store.correct_result(
            old_result["Result_ID"], corrected_by="A1", result_value="92",
            observation="Corrected from source worksheet", correction_reason="Transcription correction",
        )
        self.assertEqual(amended["Status"], "Results Entered")
        self.assertEqual(amended["Report_Version"], 2)
        self.assertTrue(amended["Is_Amended"])
        self.assertEqual(amended["Results"][0]["Result_Value"], "92")
        with self.assertRaisesRegex(ValueError, "only after verification"):
            lab_store.get_report_pdf(request["Lab_Request_ID"])
        released_again = self.verify_and_release(request)
        self.assertEqual(released_again["Report_Version"], 2)
        actions = [entry["Action"] for entry in released_again["Audit_History"]]
        self.assertIn("Released Result Amended; Reverification Required", actions)
        self.assertEqual(actions.count("Verified"), 2)
        self.assertEqual(actions.count("Report Released"), 2)

    def test_staff_duty_is_required_for_technician_and_can_be_queried(self):
        availability = lab_store.list_technician_availability(date.today(), datetime.now().time().replace(second=0, microsecond=0))
        self.assertEqual(availability[0]["Staff_ID"], "T1")
        self.assertTrue(availability[0]["On_Duty"])
        with patch.object(lab_store, "_is_on_duty", return_value=False):
            with self.assertRaisesRegex(ValueError, "not on duty"):
                lab_store.collect_samples(self.create_glucose_request()["Lab_Request_ID"], collected_by="A1", assigned_technician_id="T1")

    def test_catalogue_configuration_and_structured_ai_safety(self):
        new_test = lab_store.create_catalogue_test({
            "Test_Name": "Demo Electrolytes", "Category": "Biochemistry", "Sample_Type": "Serum",
            "Price_INR": 300, "Preparation_Instructions": "Follow clinician instructions.",
            "Processing_Time_Hours": 2, "Parameters": [{
                "Parameter_Name": "Sodium", "Data_Type": "Numeric", "Unit": "mmol/L",
                "Reference_Low": 135, "Reference_High": 145,
            }],
        })
        parameter = new_test["Parameters"][0]
        updated = lab_store.update_catalogue_parameter(new_test["Test_ID"], parameter["Parameter_ID"], {"Reference_Low": 134, "Reference_High": 146})
        self.assertEqual(updated["Reference_Low"], 134)
        request = self.create_glucose_request()
        answer = lab_store.answer_structured_question("Is my laboratory report available?", patient_id="P1")
        self.assertIn(request["Status"], [item["Status"] for item in lab_store.get_patient_history("P1")])
        self.assertIn("no released laboratory report", answer["answer"].lower())
        no_patient = lab_store.answer_structured_question("Show my test results")
        self.assertIn("Select a patient", no_patient["answer"])
        reference_answer = lab_store.answer_structured_question("What is the reference range for glucose?")
        self.assertIn("Glucose: 70", reference_answer["answer"])
        self.assertIn("99 mg/dL", reference_answer["answer"])
        blocked_write = lab_store.answer_structured_question("Please release my lab report", patient_id="P1")
        self.assertIn("cannot create, change, verify", blocked_write["answer"])
        self.assertTrue(lab_store.is_laboratory_knowledge_question("How do I prepare for a CBC?"))

    def test_api_request_workflow_and_release_gate(self):
        from fastapi.testclient import TestClient
        import main

        with TestClient(main.app) as client:
            invalid = client.post("/laboratory/requests", json={
                "Patient_ID": "NOT-REGISTERED", "Referring_Doctor_ID": "D1",
                "Test_IDs": ["GLUCOSE"],
            })
            self.assertEqual(invalid.status_code, 422)

            created = client.post("/laboratory/requests", json={
                "Patient_ID": "P1", "Referring_Doctor_ID": "D1",
                "Test_IDs": ["GLUCOSE"], "Priority": "Routine", "Requested_By": "R1",
            })
            self.assertEqual(created.status_code, 201, created.text)
            request_id = created.json()["Lab_Request_ID"]

            premature = client.post(f"/laboratory/requests/{request_id}/release", json={"Released_By": "D1"})
            self.assertEqual(premature.status_code, 409)

            collected = client.post(f"/laboratory/requests/{request_id}/collect", json={
                "Collected_By": "A1", "Assigned_Technician_ID": "T1",
            })
            self.assertEqual(collected.status_code, 200, collected.text)
            sample_id = collected.json()["Samples"][0]["Sample_ID"]
            started = client.post(f"/laboratory/requests/{request_id}/start", json={"Technician_ID": "T1"})
            self.assertEqual(started.status_code, 200, started.text)
            entered = client.post(f"/laboratory/requests/{request_id}/results", json={
                "Entered_By": "A1", "Results": [{
                    "Test_ID": "GLUCOSE", "Parameter_ID": "PAR-0004", "Result_Value": "105",
                }],
            })
            self.assertEqual(entered.status_code, 200, entered.text)
            self.assertEqual(entered.json()["Results"][0]["Flag"], "High")

            unauthorized = client.post(f"/laboratory/requests/{request_id}/release", json={"Released_By": "T1"})
            self.assertEqual(unauthorized.status_code, 409)
            verified = client.post(f"/laboratory/requests/{request_id}/verify", json={"Verified_By": "D2"})
            self.assertEqual(verified.status_code, 200, verified.text)
            released = client.post(f"/laboratory/requests/{request_id}/release", json={"Released_By": "D1"})
            self.assertEqual(released.status_code, 200, released.text)
            report = client.get(f"/laboratory/requests/{request_id}/report.pdf")
            self.assertEqual(report.status_code, 200)
            self.assertTrue(report.content.startswith(b"%PDF-1.4"))
            self.assertEqual(client.get(f"/laboratory/summary").json()["completed_tests"], 1)


if __name__ == "__main__":
    unittest.main()
