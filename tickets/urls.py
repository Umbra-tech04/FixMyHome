from django.urls import path

from tickets import views

app_name = "tickets"

urlpatterns = [
    path("hibajegyek/", views.my_tickets, name="my_tickets"),
    path("hibajegyek/uj/", views.ticket_create, name="ticket_create"),
    path("hibajegyek/<int:pk>/", views.ticket_detail, name="ticket_detail"),
    path("hibajegyek/<int:pk>/uzenet/", views.ticket_message, name="ticket_message"),
    path("hibajegyek/<int:pk>/allapot/", views.ticket_status, name="ticket_status"),
    path("hibajegyek/<int:pk>/dontes/", views.ticket_dispute_decision, name="ticket_dispute_decision"),
    path("hirdetes/<int:pk>/panasz/", views.complain, name="complain"),
    path("ugyfelszolgalat/hibajegyek/", views.support_tickets, name="support_tickets"),
]
