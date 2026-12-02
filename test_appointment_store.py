"""Focused appointment lifecycle tests using isolated temporary workbooks."""

from __future__ import annotations

import tempfile
import unittest
from contextlib import ExitStack
from datetime import date, time, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import load_workbook

import appointment_store
import main
import patient_store
import staff_store
import settings_store


class AppointmentStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_excel_file = appointment_store.EXCEL_FILE
        appointment_store.EXCEL_FILE = Path(self.temp_dir.name) / "hospital_appointments.xlsx"
        appointment_store.initialize_store()

        self.day = date.today() + timedelta(days=3)
        self.patients = {
            "pat-001": {
                "Patient_ID": "PAT-001",
                "Full_Name": "Asha Rao",
                "Record_Status": "Active",
            },
            "pat-002": {
                "Patient_ID": "PAT-002",
                "Full_Name": "Dev Shah",
                "Record_Status": "Active",
            },
        }
        self.doctors = {
            "doc-001": {
                "Staff_ID": "DOC-001",
                "Full_Name": "Dr Mira Sen",
                "Role": "Doctor",
                "Department": "Cardiology",
                "Employment_Status": "Active",
            },
            "doc-002": {
                "Staff_ID": "DOC-002",
                "Full_Name": "Dr Arjun Das",
                "Role": "Doctor",
                "Department": "Cardiology",
                "Employment_Status": "Active",
            },
        }
        self.assignments = [self._assignment("DA-001", "DOC-001", self.day, "SH-001")]
        self.shifts = [self._shift("SH-001", "09:00:00", "11:00:00")]

        self.patches = [
            patch.object(patient_store, "get_patient", side_effect=self._get_patient),
            patch.object(patient_store, "list_patients", side_effect=lambda: list(self.patients.values())),
            patch.object(staff_store, "get_staff", side_effect=self._get_staff),
            patch.object(staff_store, "list_staff", side_effect=lambda: list(self.doctors.values())),
            patch.object(staff_store, "list_duty_assignments", side_effect=lambda: list(self.assignments)),
            patch.object(staff_store, "list_shifts", side_effect=lambda: list(self.shifts)),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        appointment_store.EXCEL_FILE = self.original_excel_file
        self.temp_dir.cleanup()

    @staticmethod
    def _assignment(assignment_id, doctor_id, duty_date, shift_id, status="Assigned"):
        return {
            "Assignment_ID": assignment_id,
            "Staff_ID": doctor_id,
            "Duty_Date": duty_date.isoformat(),
            "Shift_ID": shift_id,
            "Assignment_Status": status,
        }

    @staticmethod
    def _shift(shift_id, start, end, crosses="No", status="Active"):
        return {
            "Shift_ID": shift_id,
            "Shift_Name": shift_id,
            "Start_Time": start,
            "End_Time": end,
            "Crosses_Midnight": crosses,
            "Shift_Status": status,
        }

    def _get_patient(self, patient_id):
        return self.patients.get(str(patient_id).casefold())

    def _get_staff(self, staff_id):
        return self.doctors.get(str(staff_id).casefold())

    def _booking(self, patient_id="PAT-001", doctor_id="DOC-001", day=None, slot="09:00"):
        return {
            "Patient_ID": patient_id,
            "Doctor_ID": doctor_id,
            "Department": "Cardiology",
            "Appointment_Date": day or self.day,
            "Appointment_Time": time.fromisoformat(slot),
            "Reason_For_Visit": "Routine consultation",
        }

    def test_initializes_workbook_with_expected_headers(self):
        self.assertTrue(appointment_store.EXCEL_FILE.is_file())
        workbook = load_workbook(appointment_store.EXCEL_FILE, read_only=True)
        try:
            actual_headers = tuple(
                workbook[appointment_store.SHEET_NAME].cell(row=1, column=column).value
                for column in range(1, len(appointment_store.HEADERS) + 1)
            )
        finally:
            workbook.close()

    def test_legacy_workbook_migration_keeps_booked_time_and_assigns_existing_duration(self):
        from openpyxl import Workbook, load_workbook

        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = appointment_store.SHEET_NAME
        worksheet.append(appointment_store.LEGACY_HEADERS)
        worksheet.append([
            "APT-LEGACY-001", "PAT-001", "DOC-001", "Cardiology", self.day.isoformat(), "09:30",
            "Legacy visit", "Scheduled", 1, "DA-001", "2026-12-01 08:00:00", "2026-12-01 08:00:00",
            None, None, False, None, "[]",
        ])
        workbook.save(appointment_store.EXCEL_FILE)
        workbook.close()

        appointment_store.initialize_store()
        migrated = appointment_store.get_appointment("APT-LEGACY-001")
        workbook = load_workbook(appointment_store.EXCEL_FILE, read_only=True, data_only=True)
        try:
            self.assertEqual(migrated["Appointment_Time"], "09:30")
            self.assertEqual(migrated["Duration_Minutes"], 30)
            self.assertEqual(workbook[appointment_store.SHEET_NAME].cell(row=1, column=len(appointment_store.HEADERS)).value, "Duration_Minutes")
        finally:
            workbook.close()
        self.assertEqual(actual_headers, appointment_store.HEADERS)
        self.assertEqual(appointment_store.get_appointment_summary()["total"], 0)

    def test_booking_generates_unique_ids_daily_tokens_and_occupies_slot(self):
        first = appointment_store.book_appointment(self._booking())
        second = appointment_store.book_appointment(
            self._booking(patient_id="PAT-002", slot="09:30")
        )

        self.assertEqual(first["Appointment_ID"], "APT-000001")
        self.assertEqual(second["Appointment_ID"], "APT-000002")
        self.assertEqual((first["Token_Number"], second["Token_Number"]), (1, 2))
        self.assertNotIn(
            "09:00",
            [slot["time"] for slot in appointment_store.get_available_slots("DOC-001", self.day)["slots"]],
        )

    def test_prevents_doctor_and_patient_double_booking(self):
        appointment_store.book_appointment(self._booking())
        with self.assertRaisesRegex(ValueError, "slot is unavailable"):
            appointment_store.book_appointment(self._booking(patient_id="PAT-002"))

        self.assignments.append(self._assignment("DA-002", "DOC-002", self.day, "SH-002"))
        self.shifts.append(self._shift("SH-002", "09:00:00", "11:00:00"))
        with self.assertRaisesRegex(ValueError, "slot is unavailable"):
            appointment_store.book_appointment(self._booking(doctor_id="DOC-002"))

    def test_reschedule_changes_slot_and_keeps_history(self):
        original = appointment_store.book_appointment(self._booking())
        new_day = self.day + timedelta(days=1)
        self.assignments.append(self._assignment("DA-002", "DOC-001", new_day, "SH-001"))

        updated = appointment_store.reschedule_appointment(
            original["Appointment_ID"],
            {
                **self._booking(day=new_day, slot="09:30"),
                "Rescheduled_By": "Front Desk",
                "Reschedule_Reason": "Patient requested a new date",
            },
        )

        self.assertEqual(updated["Appointment_Date"], new_day.isoformat())
        self.assertEqual(updated["Appointment_Time"], "09:30")
        self.assertEqual(updated["Token_Number"], 1)
        self.assertEqual(updated["History"][-1]["action"], "Rescheduled")
        self.assertEqual(updated["History"][-1]["details"]["previous"]["Appointment_Date"], self.day.isoformat())
        rebooked_original_day = appointment_store.book_appointment(
            self._booking(patient_id="PAT-002", day=self.day)
        )
        self.assertEqual(rebooked_original_day["Token_Number"], 2)

    def test_cancellation_frees_slot_and_is_retained_in_history(self):
        original = appointment_store.book_appointment(self._booking())
        cancelled = appointment_store.cancel_appointment(
            original["Appointment_ID"],
            cancelled_by="Front Desk",
            cancellation_reason="Patient called to cancel",
        )
        next_booking = appointment_store.book_appointment(
            self._booking(patient_id="PAT-002")
        )

        self.assertEqual(cancelled["Status"], "Cancelled")
        self.assertEqual(cancelled["History"][-1]["action"], "Cancelled")
        self.assertEqual(next_booking["Appointment_Time"], "09:00")
        self.assertEqual(next_booking["Token_Number"], 2)

    def test_overnight_shift_exposes_next_day_slots_and_accepts_booking(self):
        duty_day = self.day
        appointment_day = duty_day + timedelta(days=1)
        self.assignments = [self._assignment("DA-NIGHT", "DOC-001", duty_day, "SH-NIGHT")]
        self.shifts = [self._shift("SH-NIGHT", "22:00:00", "06:00:00", crosses="Yes")]

        availability = appointment_store.get_available_slots("DOC-001", appointment_day)
        midnight = next(slot for slot in availability["slots"] if slot["time"] == "00:00")
        booked = appointment_store.book_appointment(
            self._booking(day=appointment_day, slot="00:00")
        )

        self.assertEqual(midnight["duty_assignment_id"], "DA-NIGHT")
        self.assertEqual(booked["Duty_Assignment_ID"], "DA-NIGHT")
        self.assertEqual(booked["Appointment_Date"], appointment_day.isoformat())

    def test_rejects_past_appointment(self):
        with self.assertRaisesRegex(ValueError, "cannot be booked in the past"):
            appointment_store.book_appointment(
                self._booking(day=date.today() - timedelta(days=1))
            )

    def test_cancelled_duty_assignment_flags_linked_scheduled_appointments(self):
        booked = appointment_store.book_appointment(self._booking())
        changed = appointment_store.flag_assignment_cancellation(
            "DA-001", "Doctor duty assignment was cancelled"
        )
        flagged = appointment_store.get_appointment(booked["Appointment_ID"])

        self.assertEqual(changed, 1)
        self.assertTrue(flagged["Reschedule_Required"])
        self.assertIn("cancelled", flagged["Reschedule_Reason"])
        self.assertEqual(flagged["History"][-1]["action"], "Reschedule Required")

    def test_status_updates_follow_queue_transitions_and_are_audited(self):
        booked = appointment_store.book_appointment(self._booking())
        checked_in = appointment_store.update_appointment_status(
            booked["Appointment_ID"], status="Checked In", updated_by="Reception"
        )
        in_consultation = appointment_store.update_appointment_status(
            booked["Appointment_ID"], status="In Consultation", updated_by="Nurse"
        )
        completed = appointment_store.update_appointment_status(
            booked["Appointment_ID"], status="Completed", updated_by="Doctor"
        )

        self.assertEqual(checked_in["Status"], "Checked In")
        self.assertEqual(in_consultation["Status"], "In Consultation")
        self.assertEqual(completed["Status"], "Completed")
        self.assertEqual(completed["History"][-1]["action"], "Status Updated")
        with self.assertRaisesRegex(ValueError, "Cannot change appointment status"):
            appointment_store.update_appointment_status(
                booked["Appointment_ID"], status="Scheduled", updated_by="Doctor"
            )

    def test_ai_appointment_answers_are_live_and_never_mutate_records(self):
        booked = appointment_store.book_appointment(self._booking())
        response = appointment_store.answer_appointment_question(
            f"What appointment do I have on {self.day.isoformat()}?",
            patient_id="PAT-001",
        )
        change_request = appointment_store.answer_appointment_question(
            f"Cancel appointment {booked['Appointment_ID']}",
            patient_id="PAT-001",
        )

        self.assertEqual(response["validation_status"], "structured")
        self.assertIn(booked["Appointment_ID"], response["answer"])
        self.assertIn("cannot change records from chat", change_request["answer"])
        self.assertEqual(appointment_store.get_appointment_summary()["total"], 1)
        self.assertEqual(appointment_store.get_appointment(booked["Appointment_ID"])["Status"], "Scheduled")

    def test_ai_availability_answer_reads_roster_and_current_appointments(self):
        response = appointment_store.answer_appointment_question(
            f"What appointment slots are available for Dr Mira Sen on {self.day.isoformat()}?"
        )

        self.assertEqual(response["validation_status"], "structured")
        self.assertIn("09:00", response["answer"])
        self.assertIn("live duty assignments", response["sources"][0]["filename"].casefold())

    def test_settings_control_new_duration_tokens_horizon_and_cancellation_without_changing_old_slots(self):
        with tempfile.TemporaryDirectory() as config_dir:
            config_path = Path(config_dir)
            with ExitStack() as stack:
                stack.enter_context(patch.object(settings_store, "CONFIG_DIR", config_path))
                stack.enter_context(patch.object(settings_store, "SETTINGS_FILE", config_path / "settings.json"))
                stack.enter_context(patch.object(settings_store, "AUDIT_FILE", config_path / "settings_audit.json"))
                settings_store.initialize_settings()
                settings_store.save_settings({"appointments": {
                    "slotDurationMinutes": 20,
                    "tokenStartNumber": 5,
                    "cancellationCutoffHours": 168,
                }})
                first = appointment_store.book_appointment(self._booking(slot="09:00"))
                second = appointment_store.book_appointment(self._booking(patient_id="PAT-002", slot="09:20"))
                self.assertEqual(first["Duration_Minutes"], 20)
                self.assertEqual(first["Token_Number"], 5)
                self.assertEqual(second["Token_Number"], 6)

                settings_store.save_settings({"appointments": {"slotDurationMinutes": 45}})
                unchanged = appointment_store.get_appointment(first["Appointment_ID"])
                self.assertEqual(unchanged["Appointment_Time"], "09:00")
                self.assertEqual(unchanged["Duration_Minutes"], 20)
                openings = appointment_store.get_available_slots(
                    "DOC-001", self.day, patient_id="PAT-001", exclude_appointment_id=first["Appointment_ID"]
                )
                self.assertEqual(openings["duration_minutes"], 20)
                self.assertIn("10:00", [item["time"] for item in openings["slots"]])
                with self.assertRaisesRegex(ValueError, "cannot be cancelled within 168 hours"):
                    appointment_store.cancel_appointment(
                        first["Appointment_ID"], cancelled_by="Test desk", cancellation_reason="test"
                    )
                settings_store.save_settings({"appointments": {"bookingLimitDays": 1, "cancellationCutoffHours": 0}})
                with self.assertRaisesRegex(ValueError, "up to 1 days in advance"):
                    appointment_store.book_appointment(self._booking(patient_id="PAT-002", slot="10:00"))


class AppointmentApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_excel_file = appointment_store.EXCEL_FILE
        appointment_store.EXCEL_FILE = Path(self.temp_dir.name) / "hospital_appointments.xlsx"
        self.day = date.today() + timedelta(days=4)
        self.patient = {
            "Patient_ID": "PAT-API-001",
            "Full_Name": "API Patient",
            "Record_Status": "Active",
        }
        self.doctor = {
            "Staff_ID": "DOC-API-001",
            "Full_Name": "Dr API",
            "Role": "Doctor",
            "Department": "General Medicine",
            "Employment_Status": "Active",
        }
        self.stack = ExitStack()
        self.stack.enter_context(patch.object(patient_store, "get_patient", return_value=self.patient))
        self.stack.enter_context(patch.object(patient_store, "list_patients", return_value=[self.patient]))
        self.stack.enter_context(patch.object(staff_store, "get_staff", return_value=self.doctor))
        self.stack.enter_context(patch.object(staff_store, "list_staff", return_value=[self.doctor]))
        self.stack.enter_context(
            patch.object(
                staff_store,
                "list_duty_assignments",
                return_value=[
                    {
                        "Assignment_ID": "DA-API-001",
                        "Staff_ID": "DOC-API-001",
                        "Duty_Date": self.day.isoformat(),
                        "Shift_ID": "SH-API-001",
                        "Assignment_Status": "Assigned",
                    }
                ],
            )
        )
        self.stack.enter_context(
            patch.object(
                staff_store,
                "list_shifts",
                return_value=[
                    {
                        "Shift_ID": "SH-API-001",
                        "Start_Time": "09:00:00",
                        "End_Time": "11:00:00",
                        "Crosses_Midnight": "No",
                        "Shift_Status": "Active",
                    }
                ],
            )
        )
        self.client_context = TestClient(main.app)
        self.client = self.client_context.__enter__()

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.stack.close()
        appointment_store.EXCEL_FILE = self.original_excel_file
        self.temp_dir.cleanup()

    def _payload(self, appointment_time="09:00:00"):
        return {
            "Patient_ID": self.patient["Patient_ID"],
            "Doctor_ID": self.doctor["Staff_ID"],
            "Department": self.doctor["Department"],
            "Appointment_Date": self.day.isoformat(),
            "Appointment_Time": appointment_time,
            "Reason_For_Visit": "Consultation",
        }

    def test_appointment_api_books_filters_and_returns_live_ai_answers(self):
        availability = self.client.get(
            "/appointments/availability",
            params={"doctor_id": self.doctor["Staff_ID"], "appointment_date": self.day.isoformat()},
        )
        self.assertEqual(availability.status_code, 200)
        self.assertEqual(availability.json()["slots"][0]["time"], "09:00")

        booking = self.client.post("/appointments", json=self._payload())
        self.assertEqual(booking.status_code, 201, booking.text)
        appointment_id = booking.json()["Appointment_ID"]
        self.assertTrue(appointment_id.startswith("APT-"))

        listing = self.client.get(
            "/appointments",
            params={"date_from": self.day.isoformat(), "date_to": self.day.isoformat(), "q": "API Patient"},
        )
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()[0]["Appointment_ID"], appointment_id)

        response = self.client.post(
            "/ask",
            json={"question": f"What appointment do I have on {self.day.isoformat()}?", "patient_id": self.patient["Patient_ID"]},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["validation_status"], "structured")
        self.assertIn(appointment_id, response.json()["answer"])

    def test_booking_conflict_and_cancellation_api(self):
        first = self.client.post("/appointments", json=self._payload())
        self.assertEqual(first.status_code, 201, first.text)
        duplicate = self.client.post("/appointments", json=self._payload())
        self.assertEqual(duplicate.status_code, 409)

        appointment_id = first.json()["Appointment_ID"]
        cancelled = self.client.post(
            f"/appointments/{appointment_id}/cancel",
            json={"Cancelled_By": "API Desk", "Cancellation_Reason": "Patient requested"},
        )
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        self.assertEqual(cancelled.json()["Status"], "Cancelled")
        refreshed_availability = self.client.get(
            "/appointments/availability",
            params={"doctor_id": self.doctor["Staff_ID"], "appointment_date": self.day.isoformat()},
        )
        self.assertIn("09:00", [slot["time"] for slot in refreshed_availability.json()["slots"]])


if __name__ == "__main__":
    unittest.main()
