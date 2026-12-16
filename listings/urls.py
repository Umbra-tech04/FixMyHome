from django.urls import path

from listings import views

app_name = "listings"

urlpatterns = [
    path("hirdetes/uj/", views.ad_create, name="ad_create"),
    path("hirdeteseim/", views.my_ads, name="my_ads"),
    path("hirdetes/<int:pk>/", views.ad_detail, name="ad_detail"),
    path("hirdetes/<int:pk>/szerkesztes/", views.ad_edit, name="ad_edit"),
    path("hirdetes/<int:pk>/allapot/", views.ad_set_status, name="ad_set_status"),
    path("hirdetes/<int:pk>/kepek/", views.ad_add_images, name="ad_add_images"),
    path("hirdetes/<int:pk>/jelentkezes/", views.apply, name="apply"),
    path("hirdetes/<int:pk>/jelentes/", views.report_ad, name="report_ad"),
    path("hirdetes/<int:pk>/torles/", views.moderate, name="moderate"),
    path("hirdetes/<int:pk>/jelentkezes/visszavonas/", views.withdraw_application, name="withdraw_application"),
    path("hirdetes/<int:pk>/kivalasztas/<int:application_pk>/", views.choose_master, name="choose_master"),
    path("hirdetes/<int:pk>/megtekintes/", views.propose_inspection, name="propose_inspection"),
    path("hirdetes/<int:pk>/megtekintes/<int:application_pk>/valasz/", views.answer_inspection,
         name="answer_inspection"),
    path("helyem/", views.save_location, name="save_location"),
    path("mesterek/", views.nearby_masters, name="nearby_masters"),
    path("profil/", views.profile, name="profile"),
    path("mester/profil/", views.master_profile, name="master_profile"),
    path("mester/<int:pk>/", views.master_detail, name="master_detail"),
    path("ceg/<int:pk>/", views.company_detail, name="company_detail"),
    path("mester/hirdetesek/", views.master_ads, name="master_ads"),
    path("munkaim/", views.my_jobs, name="my_jobs"),
    path("munkaim/<int:pk>/megkezdes/", views.job_start, name="job_start"),
    path("munkaim/<int:pk>/idopont/", views.job_schedule, name="job_schedule"),
    path("munkaim/<int:pk>/fotok/", views.job_photos, name="job_photos"),
    path("naptar/", views.calendar, name="calendar"),
    path("torlesi-naplo/", views.deletion_log, name="deletion_log"),
    path("jelentesek/", views.report_list, name="report_list"),
    path("hirdetesek/", views.all_ads, name="all_ads"),
    path("mester/referenciak/", views.reference_list, name="reference_list"),
    path("mester/referenciak/<int:pk>/torles/", views.reference_delete, name="reference_delete"),
    path("szolgaltatasaim/", views.service_list, name="service_list"),
    path("szolgaltatasaim/uj/", views.service_form, name="service_create"),
    path("szolgaltatasaim/<int:pk>/szerkesztes/", views.service_form, name="service_edit"),
    path("szolgaltatasaim/<int:pk>/szuneteltetes/", views.service_toggle, name="service_toggle"),
    path("szolgaltatasaim/<int:pk>/torles/", views.service_delete, name="service_delete"),
]