from django.db import models
from django.contrib.auth.models import User


class SupervisorProfile(models.Model):
    ROLE_CHOICES = [
        ('supervisor', 'Supervisor'),
        ('administrator', 'Administrator'),
    ]
    AREA_CHOICES = [
        ('north', 'North Zone'),
        ('south', 'South Zone'),
        ('east', 'East Zone'),
        ('west', 'West Zone'),
        ('central', 'Central Zone'),
    ]
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='supervisor_profile')
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    assigned_area = models.CharField(max_length=20, choices=AREA_CHOICES, default='central')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        role_label = dict(self.ROLE_CHOICES).get(self.role, self.role)
        area_label = dict(self.AREA_CHOICES).get(self.assigned_area, self.assigned_area)
        return f"{self.user.username} - {role_label} ({area_label})"


class VoterProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    full_name = models.CharField(max_length=120, blank=True, default='')
    age = models.PositiveIntegerField(null=True, blank=True)
    aadhar_number = models.CharField(max_length=12, unique=True, null=True, blank=True)
    phone_number = models.CharField(max_length=15)
    assigned_area = models.CharField(max_length=20, choices=SupervisorProfile.AREA_CHOICES, default='central')
    face_encoding = models.JSONField(null=True, blank=True)
    is_face_verified = models.BooleanField(default=False)
    has_voted = models.BooleanField(default=False)

    def __str__(self):
        return self.full_name or self.user.username


class Candidate(models.Model):
    name = models.CharField(max_length=100)
    aadhar_number = models.CharField(max_length=12, unique=True, null=True, blank=True)
    region = models.CharField(max_length=100, default='')
    party = models.CharField(max_length=100)
    votes = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.name


class FraudLog(models.Model):
    voter = models.ForeignKey(VoterProfile, on_delete=models.SET_NULL, null=True)
    reason = models.CharField(max_length=255)
    ip_address = models.GenericIPAddressField()
    timestamp = models.DateTimeField(auto_now_add=True)
    risk_score = models.FloatField()

    def __str__(self):
        return f"{self.reason} - {self.timestamp}"