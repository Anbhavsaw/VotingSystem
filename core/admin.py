
from django.contrib import admin
from .models import SupervisorProfile, VoterProfile, Candidate, FraudLog


@admin.register(SupervisorProfile)
class SupervisorProfileAdmin(admin.ModelAdmin):
	list_display = ('user', 'role', 'created_at')
	list_filter = ('role', 'created_at')
	search_fields = ('user__username', 'user__email')


@admin.register(VoterProfile)
class VoterProfileAdmin(admin.ModelAdmin):
	list_display = ('user', 'phone_number', 'is_face_verified', 'has_voted')
	list_filter = ('is_face_verified', 'has_voted')
	search_fields = ('user__username', 'phone_number')


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
	list_display = ('name', 'region', 'party', 'votes')
	list_filter = ('party',)
	search_fields = ('name', 'region', 'party')


@admin.register(FraudLog)
class FraudLogAdmin(admin.ModelAdmin):
	list_display = ('voter', 'reason', 'risk_score', 'timestamp')
	list_filter = ('risk_score', 'timestamp')
	search_fields = ('voter__user__username', 'reason', 'ip_address')
	readonly_fields = ('timestamp',)

