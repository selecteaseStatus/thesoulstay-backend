from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from payments.admin import DateBlockForm
from payments.models import BookingNight, DateBlock


class DateBlockTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("owner", password="test-password")
        self.client.force_login(self.admin)
        self.start = timezone.localdate() + timedelta(days=10)
        self.end = self.start + timedelta(days=2)

    def test_admin_blocks_inclusive_range_and_can_remove_it(self):
        response = self.client.post("/admin/payments/dateblock/add/", {
            "start_date": self.start.isoformat(), "end_date": self.end.isoformat(), "reason": "Maintenance",
        })
        self.assertEqual(response.status_code, 302)
        block = DateBlock.objects.get()
        self.assertEqual(block.nights.count(), 3)
        availability = self.client.get("/api/payments/availability/").json()["blocked_dates"]
        self.assertEqual(availability, [(self.start + timedelta(days=i)).isoformat() for i in range(3)])
        response = self.client.post(f"/admin/payments/dateblock/{block.pk}/delete/", {"post": "yes"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(BookingNight.objects.exists())

    def test_overlapping_range_is_rejected(self):
        block = DateBlock.objects.create(start_date=self.start, end_date=self.start)
        BookingNight.objects.create(date=self.start, date_block=block)
        form = DateBlockForm({"start_date": self.start.isoformat(), "end_date": self.end.isoformat()})
        self.assertFalse(form.is_valid())

    def test_reversed_range_is_rejected(self):
        form = DateBlockForm({"start_date": self.end.isoformat(), "end_date": self.start.isoformat()})
        self.assertFalse(form.is_valid())
