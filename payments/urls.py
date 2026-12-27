from django.urls import path

from . import views

urlpatterns = [
    path("availability/", views.availability, name="booking-availability"),
    path("gallery/<slug:slug>/", views.property_photo, name="property-photo"),
    path("bookings/", views.my_bookings, name="my-bookings"),
    path("order/", views.create_order, name="razorpay-create-order"),
    path("release/", views.release_hold, name="booking-release-hold"),
    path("verify/", views.verify_payment, name="razorpay-verify-payment"),
]
