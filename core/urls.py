from django.urls import path
from . import views

app_name = 'core'

urlpatterns = [
    path('', views.login_view, name='login'),
    path('login/', views.login_view, name='login_page'),
    path('logout/', views.logout_view, name='logout'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('voters/<int:voter_id>/', views.voter_detail, name='voter_detail'),
    path('voters/manage/', views.voter_management, name='voter_management'),
    path('voters/<int:voter_id>/edit/', views.voter_edit, name='voter_edit'),
    path('voters/<int:voter_id>/delete/', views.voter_delete, name='voter_delete'),
    path('supervisor-home/', views.supervisor_home, name='supervisor_home'),
    path('voters/', views.voter_register, name='voter_register'),
    path('candidates/', views.candidate_management, name='candidate_management'),
    path('supervisors/', views.supervisor_management, name='supervisor_management'),
    path('face-verify/', views.face_verify_view, name='face_verify'),
    path('otp/', views.otp_view, name='otp_view'),
    path('voting/', views.voting_panel, name='voting_panel'),
]
