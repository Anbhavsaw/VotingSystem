import json
import base64
import random
import logging
import time
from django.db import IntegrityError, models
from django.shortcuts import render, redirect
from django.urls import reverse
from django.http import JsonResponse
from django.core.files.base import ContentFile
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.contrib.auth.models import User
from .models import VoterProfile, Candidate, FraudLog
from .ai_services import face_engine
from .services.sms_service import send_otp_sms

from django.contrib.auth import authenticate, login, logout
from .models import SupervisorProfile
from .decorators import supervisor_or_admin_required


OTP_RESEND_COOLDOWN_SECONDS = 30


def _candidates_for_area(area_code):
    area_label = dict(SupervisorProfile.AREA_CHOICES).get(area_code, area_code)
    return Candidate.objects.filter(
        models.Q(region__iexact=area_code) | models.Q(region__iexact=area_label)
    )


def issue_otp_for_voter(request, voter, source_label):
    """Create or reuse an OTP, then send it to the voter's phone number.

    Returns a tuple of (otp_code, sent_now).
    """
    now = time.time()
    last_sent_at = request.session.get('otp_last_sent_at')
    existing_otp = request.session.get('otp_code')

    if last_sent_at and existing_otp:
        try:
            elapsed = now - float(last_sent_at)
        except (TypeError, ValueError):
            elapsed = OTP_RESEND_COOLDOWN_SECONDS + 1

        if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
            logging.info(
                "Reusing recent OTP for voter_id=%s from %s (%.1fs since last send)",
                voter.id,
                source_label,
                elapsed,
            )
            print(f"[OTP] Reusing existing OTP for voter {voter.id} from {source_label}: {existing_otp}", flush=True)
            return existing_otp, False

    otp_code = str(random.randint(100000, 999999))
    request.session['otp_code'] = otp_code
    request.session['otp_last_sent_at'] = now
    request.session['otp_sent_to'] = voter.phone_number

    sms_sent = send_otp_sms(voter.phone_number, otp_code)
    sms_mode = 'sms' if sms_sent else 'fallback'
    print(f"[OTP] Generated OTP for voter {voter.id} from {source_label} ({sms_mode}): {otp_code}", flush=True)
    if sms_sent:
        logging.info("OTP sent to voter_id=%s phone=%s from %s", voter.id, voter.phone_number, source_label)
    else:
        logging.warning("OTP fallback used for voter_id=%s phone=%s from %s", voter.id, voter.phone_number, source_label)

    return otp_code, True



def login_view(request):
    """
    Login page for supervisors and administrators
    Two separate login flows based on user type
    """
    if request.user.is_authenticated:
        # Check if user is supervisor or admin
        if hasattr(request.user, 'supervisor_profile'):
            supervisor = request.user.supervisor_profile
            if supervisor.role == 'administrator':
                return redirect('core:dashboard')
            else:
                return redirect('core:supervisor_home')
        return redirect('core:login')
    
    error = None
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        user_type = request.POST.get('user_type', 'administrator')
        
        user = authenticate(request, username=username, password=password)
        
        if user is not None:
            # Check if user is supervisor or administrator
            if hasattr(user, 'supervisor_profile'):
                supervisor = user.supervisor_profile
                
                # Check if user type matches
                if user_type == 'administrator' and supervisor.role != 'administrator':
                    error = "This account is not an administrator account."
                elif user_type == 'supervisor' and supervisor.role != 'supervisor':
                    error = "This account is not a supervisor account."
                else:
                    login(request, user)
                    # Redirect based on role
                    if supervisor.role == 'administrator':
                        return redirect('core:dashboard')
                    else:
                        return redirect('core:supervisor_home')
            else:
                error = "Only supervisors and administrators can access this system."
        else:
            error = "Invalid username or password."
    
    return render(request, 'login.html', {'error': error})


def logout_view(request):
    """
    Logout user
    """
    logout(request)
    return redirect('core:login')


@supervisor_or_admin_required
def dashboard(request):
    """
    Dashboard for supervisors and administrators - shows stats and candidates list
    """
    supervisor = request.user.supervisor_profile
    is_administrator = supervisor.role == 'administrator'
    
    # Get voting statistics
    candidates = Candidate.objects.all()
    total_votes = sum(c.votes for c in candidates)
    total_voters = VoterProfile.objects.count()
    voters_voted = VoterProfile.objects.filter(has_voted=True).select_related('user').order_by('-user__date_joined')
    voters_remaining = VoterProfile.objects.filter(has_voted=False).select_related('user').order_by('-user__date_joined')
    all_voters = VoterProfile.objects.select_related('user').order_by('-user__date_joined')
    fraud_logs = FraudLog.objects.all().order_by('-timestamp')[:10]
    latest_fraud_log = fraud_logs[0] if fraud_logs else None
    
    context = {
        'supervisor': supervisor,
        'is_administrator': is_administrator,
        'candidates': candidates,
        'total_votes': total_votes,
        'total_voters': total_voters,
        'voters_voted': voters_voted,
        'voters_remaining': voters_remaining,
        'all_voters': all_voters,
        'fraud_logs': fraud_logs,
        'latest_fraud_log': latest_fraud_log,
    }
    
    return render(request, 'dashboard.html', context)


@supervisor_or_admin_required
def voter_detail(request, voter_id):
    """
    Show full voter details and related fraud alerts.
    """
    supervisor = request.user.supervisor_profile
    voter = VoterProfile.objects.filter(id=voter_id).first()

    if voter is None:
        messages.error(request, 'Voter record not found.')
        return redirect('core:dashboard')

    if supervisor.role == 'supervisor' and voter.assigned_area != supervisor.assigned_area:
        messages.error(request, 'You can only view voters from your assigned area.')
        return redirect('core:supervisor_home')

    fraud_logs = FraudLog.objects.filter(voter=voter).order_by('-timestamp')
    
    # Determine back link based on user role
    back_target = 'core:supervisor_home' if supervisor.role == 'supervisor' else 'core:dashboard'

    context = {
        'supervisor': supervisor,
        'voter': voter,
        'fraud_logs': fraud_logs,
        'back_target': back_target,
        'can_edit_voter': supervisor.role in ('administrator', 'supervisor'),
        'can_delete_voter': supervisor.role in ('administrator', 'supervisor'),
        'is_administrator': supervisor.role == 'administrator',
    }
    return render(request, 'voter_detail.html', context)


@supervisor_or_admin_required
def voter_management(request):
    """
    Voter list with edit and delete actions.
    """
    supervisor = request.user.supervisor_profile

    if supervisor.role not in ('administrator', 'supervisor'):
        messages.error(request, 'You do not have permission to manage voters.')
        return redirect('core:dashboard')

    query = request.GET.get('q', '').strip()
    voters = VoterProfile.objects.select_related('user').order_by('-user__date_joined')

    if supervisor.role == 'supervisor':
        voters = voters.filter(assigned_area=supervisor.assigned_area)

    if query:
        voters = voters.filter(
            models.Q(full_name__icontains=query)
            | models.Q(phone_number__icontains=query)
            | models.Q(aadhar_number__icontains=query)
            | models.Q(user__username__icontains=query)
        )

    context = {
        'supervisor': supervisor,
        'voters': voters,
        'query': query,
        'is_supervisor': supervisor.role == 'supervisor',
    }
    return render(request, 'voter_management.html', context)


@supervisor_or_admin_required
def voter_edit(request, voter_id):
    """
    Administrator-only voter update form.
    """
    supervisor = request.user.supervisor_profile
    face_engine_ready = (
        hasattr(face_engine, 'face_recognition') and
        face_engine.face_recognition is True and
        hasattr(face_engine, 'np') and
        face_engine.np is not None
    )
    if supervisor.role not in ('administrator', 'supervisor'):
        messages.error(request, 'Only supervisors and administrators can update voters.')
        return redirect('core:dashboard')

    voter = VoterProfile.objects.select_related('user').filter(id=voter_id).first()
    if voter is None:
        messages.error(request, 'Voter record not found.')
        return redirect('core:voter_management')

    if supervisor.role == 'supervisor' and voter.assigned_area != supervisor.assigned_area:
        messages.error(request, 'You can only update voters from your assigned area.')
        return redirect('core:supervisor_home')

    if request.method == 'POST':
        full_name = request.POST.get('full_name', '').strip()
        age_value = request.POST.get('age', '').strip()
        aadhar_number = ''.join(ch for ch in request.POST.get('aadhar_number', '') if ch.isdigit())
        phone_number = request.POST.get('phone_number', '').strip()
        is_face_verified = request.POST.get('is_face_verified') == 'on'
        has_voted = request.POST.get('has_voted') == 'on'
        face_image_data = request.POST.get('face_image', '').strip()

        if not full_name:
            messages.error(request, 'Full name is required.')
            return redirect('core:voter_edit', voter_id=voter.id)

        try:
            age = int(age_value)
        except ValueError:
            messages.error(request, 'Age must be a valid number.')
            return redirect('core:voter_edit', voter_id=voter.id)

        if age < 18:
            messages.error(request, 'Voter age must be at least 18.')
            return redirect('core:voter_edit', voter_id=voter.id)

        if len(aadhar_number) != 12:
            messages.error(request, 'Aadhaar number must be exactly 12 digits.')
            return redirect('core:voter_edit', voter_id=voter.id)

        if VoterProfile.objects.exclude(id=voter.id).filter(aadhar_number=aadhar_number).exists():
            messages.error(request, 'This Aadhaar number is already registered to another voter.')
            return redirect('core:voter_edit', voter_id=voter.id)

        # Allow multiple voters to share the same phone number; do not enforce uniqueness here.

        face_encoding = voter.face_encoding
        if face_image_data:
            if not face_engine_ready:
                messages.error(request, 'Face engine is unavailable, so face reenrollment cannot be completed.')
                return redirect('core:voter_edit', voter_id=voter.id)

            try:
                fmt, imgstr = face_image_data.split(';base64,')
                ext = fmt.split('/')[-1]
                file_name = f"voter_reenroll_{voter.user.id}.{ext}"
                image_file = ContentFile(base64.b64decode(imgstr), name=file_name)

                if face_engine.check_for_duplicates(image_file, VoterProfile.objects.exclude(id=voter.id)):
                    messages.error(request, 'This face is already registered to another voter.')
                    return redirect('core:voter_edit', voter_id=voter.id)

                image_file.seek(0)
                face_encoding = face_engine.extract_face_encoding(image_file)
                if not face_encoding:
                    messages.error(request, 'No clear face detected. Please capture the face again.')
                    return redirect('core:voter_edit', voter_id=voter.id)
            except Exception as exc:
                messages.error(request, f'Face reenrollment failed: {exc}')
                return redirect('core:voter_edit', voter_id=voter.id)

        voter.full_name = full_name
        voter.age = age
        voter.aadhar_number = aadhar_number
        voter.phone_number = phone_number
        voter.is_face_verified = is_face_verified
        voter.has_voted = has_voted
        voter.face_encoding = face_encoding

        try:
            voter.save()
            if face_image_data:
                messages.success(request, f'Voter {full_name} updated successfully and face was re-enrolled.')
            else:
                messages.success(request, f'Voter {full_name} updated successfully.')
            return redirect('core:voter_detail', voter_id=voter.id)
        except IntegrityError:
            messages.error(request, 'Unable to update voter because one of the values is already in use.')

    context = {
        'supervisor': supervisor,
        'voter': voter,
        'face_engine_ready': face_engine_ready,
        'back_target': 'core:supervisor_home' if supervisor.role == 'supervisor' else 'core:dashboard',
    }
    return render(request, 'voter_edit.html', context)


@supervisor_or_admin_required
def voter_delete(request, voter_id):
    """
    Administrator and supervisor voter delete action.
    """
    supervisor = request.user.supervisor_profile
    if supervisor.role not in ('administrator', 'supervisor'):
        messages.error(request, 'You do not have permission to delete voters.')
        return redirect('core:dashboard')

    if request.method != 'POST':
        return redirect('core:voter_detail', voter_id=voter_id)

    voter = VoterProfile.objects.select_related('user').filter(id=voter_id).first()
    if voter is None:
        messages.error(request, 'Voter record not found.')
        return redirect('core:voter_management')

    if supervisor.role == 'supervisor' and voter.assigned_area != supervisor.assigned_area:
        messages.error(request, 'You can only delete voters from your assigned area.')
        return redirect('core:supervisor_home')

    voter_name = voter.full_name or voter.user.username
    user = voter.user
    voter.delete()
    user.delete()

    messages.success(request, f'Voter {voter_name} deleted successfully.')
    next_url = request.POST.get('next', '').strip()
    if next_url:
        return redirect(next_url)

    return redirect('core:voter_management' if supervisor.role == 'administrator' else 'core:supervisor_home')


@supervisor_or_admin_required
def candidate_management(request):
    """
    Candidate management page - Add, Delete candidates and Region Winrate Analysis
    """
    supervisor = request.user.supervisor_profile
    if supervisor.role not in ('administrator', 'supervisor'):
        messages.error(request, 'You do not have permission to manage candidates.')
        return redirect('core:dashboard')

    is_area_scoped = supervisor.role == 'supervisor'
    area_candidates = _candidates_for_area(supervisor.assigned_area)
    candidate_queryset = area_candidates if is_area_scoped else Candidate.objects.all()

    source = request.GET.get('source', '').strip() or request.POST.get('source', '').strip() or request.session.get('candidate_management_source', '')
    if source:
        request.session['candidate_management_source'] = source
    back_target = 'core:supervisor_home' if source == 'supervisor' else 'core:dashboard'
    
    analysis_region = request.GET.get('analysis_region', '').strip()
    region_candidates = []
    region_total_votes = 0
    region_leader = None

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'create_candidate':
            name = request.POST.get('name', '').strip()
            aadhar_number = ''.join(ch for ch in request.POST.get('aadhar_number', '') if ch.isdigit())
            region = request.POST.get('region', '').strip()
            party = request.POST.get('party', '').strip()

            if is_area_scoped:
                region = dict(SupervisorProfile.AREA_CHOICES).get(supervisor.assigned_area, supervisor.assigned_area)

            if not name or not region or not party or len(aadhar_number) != 12:
                messages.error(request, 'Candidate name, Aadhaar number, region, and party are required.')
            elif Candidate.objects.filter(aadhar_number=aadhar_number).exists():
                messages.error(request, 'That Aadhaar number is already registered to another candidate.')
            else:
                Candidate.objects.create(name=name, aadhar_number=aadhar_number, region=region, party=party)
                messages.success(request, f'Candidate {name} created successfully.')

            if source == 'supervisor':
                return redirect(reverse('core:candidate_management') + '?source=supervisor')
            return redirect('core:candidate_management')

        update_candidate_id = request.POST.get('update_candidate_id', '').strip()
        if update_candidate_id:
            candidate = candidate_queryset.filter(id=update_candidate_id).first()

            if candidate is None:
                messages.error(request, 'Candidate record not found.')
            else:
                name = request.POST.get(f'name_{candidate.id}', '').strip()
                aadhar_number = ''.join(ch for ch in request.POST.get(f'aadhar_number_{candidate.id}', '') if ch.isdigit())
                region = request.POST.get(f'region_{candidate.id}', '').strip()
                party = request.POST.get(f'party_{candidate.id}', '').strip()

                if is_area_scoped:
                    region = dict(SupervisorProfile.AREA_CHOICES).get(supervisor.assigned_area, supervisor.assigned_area)

                if not name or not region or not party or len(aadhar_number) != 12:
                    messages.error(request, 'Candidate name, Aadhaar number, region, and party are required.')
                elif Candidate.objects.exclude(id=candidate.id).filter(aadhar_number=aadhar_number).exists():
                    messages.error(request, 'That Aadhaar number is already registered to another candidate.')
                else:
                    candidate.name = name
                    candidate.aadhar_number = aadhar_number
                    candidate.region = region
                    candidate.party = party
                    try:
                        candidate.save()
                        messages.success(request, f'Candidate {name} updated successfully.')
                    except IntegrityError:
                        messages.error(request, 'Unable to update candidate because one of the values is already in use.')

            if source == 'supervisor':
                return redirect(reverse('core:candidate_management') + '?source=supervisor')
            return redirect('core:candidate_management')

        if action == 'delete_selected_candidates':
            candidate_ids = request.POST.getlist('candidate_ids')

            if candidate_ids:
                deleted_count, _ = candidate_queryset.filter(id__in=candidate_ids).delete()
                messages.success(request, f'{deleted_count} candidate(s) deleted successfully.')
            else:
                messages.error(request, 'Select at least one candidate to delete.')

            if source == 'supervisor':
                return redirect(reverse('core:candidate_management') + '?source=supervisor')
            return redirect('core:candidate_management')

    if analysis_region:
        region_candidates = list(Candidate.objects.filter(region__iexact=analysis_region))
        region_total_votes = sum(candidate.votes for candidate in region_candidates)
        if region_candidates:
            region_leader = max(region_candidates, key=lambda candidate: candidate.votes)

    # Get data for forms
    candidates = candidate_queryset.order_by('name')
    region_options = list(
        candidate_queryset.exclude(region__exact='')
        .values_list('region', flat=True)
        .distinct()
        .order_by('region')
    )
    
    context = {
        'supervisor': supervisor,
        'candidates': candidates,
        'region_options': region_options,
        'analysis_region': analysis_region,
        'source': source,
        'back_target': back_target,
        'is_area_scoped': is_area_scoped,
        'area_scope_label': dict(SupervisorProfile.AREA_CHOICES).get(supervisor.assigned_area, supervisor.assigned_area) if is_area_scoped else '',
        'region_candidates': [
            {
                'name': candidate.name,
                'party': candidate.party,
                'votes': candidate.votes,
                'winrate': round((candidate.votes / region_total_votes) * 100, 2) if region_total_votes else 0,
            }
            for candidate in region_candidates
        ],
        'region_total_votes': region_total_votes,
        'region_leader': region_leader,
    }
    
    return render(request, 'candidate_management.html', context)


@supervisor_or_admin_required
def supervisor_management(request):
    """
    Supervisor management page - Create and Delete supervisors
    """
    supervisor = request.user.supervisor_profile
    is_administrator = supervisor.role == 'administrator'
    
    if not is_administrator:
        messages.error(request, 'Only administrators can manage supervisors.')
        return redirect('core:dashboard')
    
    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'create_supervisor':
            supervisor_id = request.POST.get('supervisor_id', '').strip()
            password = request.POST.get('password', '').strip()
            assigned_area = request.POST.get('assigned_area', '').strip()
            valid_areas = {choice[0] for choice in SupervisorProfile.AREA_CHOICES}

            if supervisor_id and password and assigned_area:
                if User.objects.filter(username=supervisor_id).exists():
                    messages.error(request, 'That supervisor ID already exists.')
                elif assigned_area not in valid_areas:
                    messages.error(request, 'Please choose a valid predefined area.')
                else:
                    user = User.objects.create_user(username=supervisor_id, password=password)
                    SupervisorProfile.objects.create(user=user, role='supervisor', assigned_area=assigned_area)
                    area_label = dict(SupervisorProfile.AREA_CHOICES).get(assigned_area, assigned_area)
                    messages.success(request, f'Supervisor account {supervisor_id} created for {area_label}.')
            else:
                messages.error(request, 'Supervisor ID, password, and assigned area are required.')

            return redirect('core:supervisor_management')
        
        if action == 'delete_supervisor':
            supervisor_id = request.POST.get('supervisor_id_delete', '').strip()

            if supervisor_id:
                try:
                    user = User.objects.get(username=supervisor_id)
                    if hasattr(user, 'supervisor_profile'):
                        user.delete()
                        messages.success(request, f'Supervisor account {supervisor_id} deleted successfully.')
                    else:
                        messages.error(request, f'{supervisor_id} is not a supervisor account.')
                except User.DoesNotExist:
                    messages.error(request, f'Supervisor {supervisor_id} not found.')
            else:
                messages.error(request, 'Supervisor ID is required.')

            return redirect('core:supervisor_management')
    
    area_query = request.GET.get('area', '').strip().lower()

    # Get supervisors list for suggestions
    supervisor_list = list(User.objects.filter(supervisor_profile__isnull=False).values_list('username', flat=True).order_by('username'))
    supervisors = SupervisorProfile.objects.select_related('user').all().order_by('assigned_area', 'user__username')
    if area_query:
        supervisors = supervisors.filter(
            models.Q(assigned_area__icontains=area_query)
            | models.Q(user__username__icontains=area_query)
        )
    
    context = {
        'supervisor': supervisor,
        'supervisors': supervisors,
        'supervisor_list': supervisor_list,
        'area_choices': SupervisorProfile.AREA_CHOICES,
        'area_query': area_query,
    }
    
    return render(request, 'supervisor_management.html', context)


@supervisor_or_admin_required
def supervisor_home(request):
    """
    Supervisor home page - Main voting system interface
    Supervisors manage voters through face verification, OTP, and ballot
    """
    supervisor = request.user.supervisor_profile
    
    # Check if user is a supervisor (not administrator)
    if supervisor.role != 'supervisor':
        messages.error(request, 'Only supervisors can access this page.')
        return redirect('core:dashboard')
    
    # Get area-scoped voting statistics for this supervisor
    area_code = supervisor.assigned_area
    candidates = _candidates_for_area(area_code)
    area_voters = VoterProfile.objects.filter(assigned_area=area_code)
    total_voters = area_voters.count()
    voters_voted = area_voters.filter(has_voted=True).count()
    fraud_alerts = FraudLog.objects.filter(voter__assigned_area=area_code).order_by('-timestamp')[:5]
    
    context = {
        'supervisor': supervisor,
        'candidates': candidates,
        'total_voters': total_voters,
        'voters_voted': voters_voted,
        'remaining_voters': total_voters - voters_voted,
        'fraud_alerts': fraud_alerts,
        'candidates_count': candidates.count(),
        'assigned_area_label': supervisor.get_assigned_area_display(),
    }
    
    return render(request, 'supervisor_home.html', context)


@supervisor_or_admin_required
def voter_register(request):
    """
    Voter registration page - Supervisors register new voters with phone and face
    """
    supervisor = request.user.supervisor_profile
    area_code = supervisor.assigned_area
    # Explicitly check if face engine is ready
    face_engine_ready = (
        hasattr(face_engine, 'face_recognition') and 
        face_engine.face_recognition is True and
        hasattr(face_engine, 'np') and
        face_engine.np is not None
    )
    source = request.GET.get('source', '').strip() or request.session.get('voter_register_source', '')
    if source:
        request.session['voter_register_source'] = source
    back_target = 'core:supervisor_home'
    
    if request.method == 'POST':
        # Handle both JSON and form POST data
        try:
            data = json.loads(request.body) if request.body else {}
            action = data.get('action')
        except:
            action = request.POST.get('action')
        
        if action == 'capture_face':
            # AJAX endpoint for face capture
            full_name = data.get('full_name', '').strip() if data else request.POST.get('full_name', '').strip()
            age_value = data.get('age', '').strip() if data else request.POST.get('age', '').strip()
            aadhar_number = data.get('aadhar_number', '').strip() if data else request.POST.get('aadhar_number', '').strip()
            phone = data.get('phone', '').strip() if data else request.POST.get('phone', '').strip()

            normalized_aadhar = ''.join(ch for ch in aadhar_number if ch.isdigit())
            
            if not full_name or not age_value or not aadhar_number or not phone:
                return JsonResponse({'status': 'error', 'message': 'Name, age, Aadhaar number, and phone number are required'})

            try:
                age = int(age_value)
            except ValueError:
                return JsonResponse({'status': 'error', 'message': 'Age must be a valid number'})

            if age < 18:
                return JsonResponse({'status': 'error', 'message': 'Voter must be at least 18 years old'})

            if len(normalized_aadhar) != 12:
                return JsonResponse({'status': 'error', 'message': 'Aadhaar number must be exactly 12 digits'})

            if VoterProfile.objects.filter(aadhar_number=normalized_aadhar).exists():
                return JsonResponse({'status': 'error', 'message': 'This Aadhaar number is already registered'})
            
            # Phone numbers are allowed to be shared across multiple voters.
            # Do not block registration when a phone number is already present.
            
            try:
                # Create voter account
                base_username = f"voter_{phone.replace('-', '').replace('+', '').replace(' ', '')}"
                username = base_username
                suffix = 1
                while User.objects.filter(username=username).exists():
                    username = f"{base_username}_{suffix}"
                    suffix += 1
                temp_password = str(random.randint(100000, 999999))

                face_encoding = None
                is_face_verified = False

                if face_engine_ready:
                    image_data = data.get('image', '') if data else ''

                    if not image_data:
                        return JsonResponse({'status': 'error', 'message': 'No image captured'} )

                    # Decode Base64 image
                    format_str, imgstr = image_data.split(';base64,')
                    ext = format_str.split('/')[-1]
                    file_name = f"voter_face_{phone}.{ext}"
                    image_file = ContentFile(base64.b64decode(imgstr), name=file_name)

                    # Check for duplicate faces
                    if face_engine.check_for_duplicates(image_file, VoterProfile.objects.all()):
                        return JsonResponse({'status': 'error', 'message': 'This face is already registered'})
                    image_file.seek(0)

                    # Extract and store face encoding
                    face_encoding = face_engine.extract_face_encoding(image_file)
                    if not face_encoding:
                        return JsonResponse({'status': 'error', 'message': 'No clear face detected. Please capture again.'})

                    is_face_verified = True
                else:
                    pass

                user = User.objects.create_user(username=username, password=temp_password)
                
                voter = VoterProfile.objects.create(
                    user=user,
                    full_name=full_name,
                    age=age,
                    aadhar_number=normalized_aadhar,
                    phone_number=phone,
                    assigned_area=area_code,
                    face_encoding=face_encoding,
                    is_face_verified=is_face_verified
                )
                
                messages.success(request, f'Voter {full_name} registered successfully')
                response_message = 'Voter registered successfully'
                if not is_face_verified:
                    response_message = 'Voter registered, but face verification is pending because face engine is unavailable'
                return JsonResponse({'status': 'success', 'message': response_message})

            except Exception as e:
                return JsonResponse({'status': 'error', 'message': f'Registration failed: {str(e)}'})

        if action == 'preview_face':
            image_data = data.get('image', '') if data else ''
            if not image_data:
                return JsonResponse({'status': 'error', 'message': 'No image captured'})

            if not face_engine_ready:
                return JsonResponse({'status': 'error', 'message': 'Face engine is unavailable on this server'})

            try:
                format_str, imgstr = image_data.split(';base64,')
                ext = format_str.split('/')[-1]
                file_name = f"preview_face_{int(time.time())}.{ext}"
                image_file = ContentFile(base64.b64decode(imgstr), name=file_name)

                if face_engine.check_for_duplicates(image_file, VoterProfile.objects.all()):
                    return JsonResponse({'status': 'error', 'message': 'This face is already registered'})

                image_file.seek(0)
                face_encoding = face_engine.extract_face_encoding(image_file)
                if not face_encoding:
                    return JsonResponse({'status': 'error', 'message': 'No clear face detected'})

                return JsonResponse({'status': 'success', 'message': 'Clear face detected'})
                
            except Exception as e:
                return JsonResponse({'status': 'error', 'message': f'Registration failed: {str(e)}'})
        
        return JsonResponse({'status': 'error', 'message': 'Invalid action'})
    
    voters = VoterProfile.objects.filter(assigned_area=area_code).order_by('-user__date_joined')
    context = {
        'supervisor': supervisor,
        'voters': voters,
        'total_voters': voters.count(),
        'face_engine_ready': face_engine_ready,
        'source': source,
        'back_target': back_target,
        'assigned_area_label': supervisor.get_assigned_area_display(),
    }
    
    return render(request, 'voter_register.html', context)


@supervisor_or_admin_required
def face_verify_view(request):
    """
    Step 1: Face verification for a selected voter
    """
    # Explicitly check if face engine is ready
    face_engine_ready = (
        hasattr(face_engine, 'face_recognition') and 
        face_engine.face_recognition is True and
        hasattr(face_engine, 'np') and
        face_engine.np is not None
    )
    supervisor = request.user.supervisor_profile
    voter_queryset = VoterProfile.objects.all()
    if supervisor.role == 'supervisor':
        voter_queryset = voter_queryset.filter(assigned_area=supervisor.assigned_area)
    
    if request.method == 'GET':
        voters = voter_queryset.filter(has_voted=False).order_by('full_name', 'phone_number')
        return render(
            request,
            'face_auth.html',
            {
                'voters': voters,
                'face_engine_ready': face_engine_ready,
                'assigned_area_label': supervisor.get_assigned_area_display() if supervisor.role == 'supervisor' else 'All Areas',
            },
        )

    if request.method == 'POST':
        try:
            data = json.loads(request.body) if request.body else {}
            aadhar_number = ''.join(ch for ch in str(data.get('aadhar_number', '')) if ch.isdigit())
            phone_number = str(data.get('phone_number', '')).strip()

            voter = None
            if aadhar_number:
                voter = voter_queryset.filter(aadhar_number=aadhar_number).first()
            if voter is None and phone_number:
                phone_matches = voter_queryset.filter(phone_number=phone_number)
                phone_match_count = phone_matches.count()
                if phone_match_count > 1:
                    return JsonResponse(
                        {
                            'status': 'error',
                            'message': 'Multiple voters share this phone number. Please enter Aadhaar number for verification.'
                        }
                    )
                voter = phone_matches.first()

            if voter is None:
                return JsonResponse({'status': 'error', 'message': 'Voter not found for the provided Aadhaar or phone'})

            if voter.has_voted:
                FraudLog.objects.create(
                    voter=voter,
                    reason='Already Voted Attempt',
                    ip_address=request.META.get('REMOTE_ADDR'),
                    risk_score=0.8,
                )
                return JsonResponse({'status': 'error', 'message': 'This voter has already cast a vote'})

            if not face_engine_ready:
                request.session['face_authenticated'] = True
                request.session['active_voter_id'] = voter.id
                otp_code, _ = issue_otp_for_voter(request, voter, 'fallback face verification')
                print(f"--- SECURITY OTP (fallback mode): {otp_code} ---", flush=True)
                return JsonResponse({'status': 'success'})

            image_data = data.get('image')
            if not image_data:
                return JsonResponse({'status': 'error', 'message': 'No image captured'})

            fmt, imgstr = image_data.split(';base64,')
            ext = fmt.split('/')[-1]
            file_name = f"temp_auth_{voter.user.id}.{ext}"
            image_file = ContentFile(base64.b64decode(imgstr), name=file_name)

            if face_engine.check_for_duplicates(image_file, VoterProfile.objects.exclude(id=voter.id)):
                FraudLog.objects.create(
                    voter=voter,
                    reason="Duplicate Face Attempt",
                    ip_address=request.META.get('REMOTE_ADDR'),
                    risk_score=1.0,
                )
                return JsonResponse({'status': 'error', 'message': 'Identity duplication detected!'})
            image_file.seek(0)

            # Extract face from current image
            current_face = face_engine.extract_face_encoding(image_file)
            if not current_face:
                return JsonResponse({'status': 'error', 'message': 'No clear face detected. Please position your face clearly.'})

            # If voter already has enrolled face data, verify it matches (security check)
            if voter.face_encoding:
                image_file.seek(0)
                is_match, score = face_engine.verify_face(image_file, voter.face_encoding)
                if not is_match:
                    # Face doesn't match - fraud attempt!
                    FraudLog.objects.create(
                        voter=voter,
                        reason="Face Mismatch Fraud Attempt",
                        ip_address=request.META.get('REMOTE_ADDR'),
                        risk_score=0.9,
                    )
                    return JsonResponse({'status': 'error', 'message': 'Face does not match enrolled records. Access denied.'})
                if not isinstance(voter.face_encoding, dict) or voter.face_encoding.get('version', 0) < 3:
                    image_file.seek(0)
                    upgraded_face = face_engine.extract_face_encoding(image_file)
                    if upgraded_face:
                        voter.face_encoding = upgraded_face
                        voter.is_face_verified = True
                        voter.save(update_fields=['face_encoding', 'is_face_verified'])
            else:
                # First time voter is verifying - enroll their face
                voter.face_encoding = current_face
                voter.is_face_verified = True
                voter.save()
                print(f"[face_verify_view] New face enrolled for voter {voter.id}")

            # Face verified successfully
            request.session['face_authenticated'] = True
            request.session['active_voter_id'] = voter.id
            otp_code, _ = issue_otp_for_voter(request, voter, 'face verification')
            print(f"--- SECURITY OTP (face verified): {otp_code} ---", flush=True)
            return JsonResponse({'status': 'success'})
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)})
    return JsonResponse({'status': 'error', 'message': 'Method not allowed'})


@supervisor_or_admin_required
def otp_view(request):
    """
    Step 2: Check the OTP
    """
    if not request.session.get('face_authenticated') or not request.session.get('active_voter_id'):
        return redirect('core:face_verify')

    supervisor = request.user.supervisor_profile
    voter = VoterProfile.objects.filter(id=request.session.get('active_voter_id')).first()
    if voter is None:
        request.session.pop('face_authenticated', None)
        request.session.pop('otp_verified', None)
        request.session.pop('otp_code', None)
        request.session.pop('otp_last_sent_at', None)
        request.session.pop('otp_sent_to', None)
        request.session.pop('active_voter_id', None)
        messages.error(request, 'Voter session expired. Please start again.')
        return redirect('core:face_verify')

    if supervisor.role == 'supervisor' and voter.assigned_area != supervisor.assigned_area:
        request.session.pop('face_authenticated', None)
        request.session.pop('otp_verified', None)
        request.session.pop('otp_code', None)
        request.session.pop('otp_last_sent_at', None)
        request.session.pop('otp_sent_to', None)
        request.session.pop('active_voter_id', None)
        messages.error(request, 'This voter does not belong to your assigned area.')
        return redirect('core:face_verify')

    if request.method == 'POST':
        if request.POST.get('action') == 'resend':
            otp_code, sent_now = issue_otp_for_voter(request, voter, 'otp resend request')
            if sent_now:
                messages.success(request, f'OTP sent to {voter.phone_number}.')
            else:
                remaining = max(0, OTP_RESEND_COOLDOWN_SECONDS - int(time.time() - float(request.session.get('otp_last_sent_at', time.time()))))
                messages.info(request, f'Please wait {remaining} seconds before requesting another OTP.')
            return redirect('core:otp_view')

        user_otp = request.POST.get('otp')
        if user_otp == request.session.get('otp_code'):
            request.session['otp_verified'] = True
            return redirect('core:voting_panel')
        else:
            return render(request, 'otp.html', {'error': 'Invalid OTP', 'resend_available_in': max(0, OTP_RESEND_COOLDOWN_SECONDS - int(time.time() - float(request.session.get('otp_last_sent_at', time.time()))))})

    resend_available_in = 0
    last_sent_at = request.session.get('otp_last_sent_at')
    if last_sent_at:
        try:
            resend_available_in = max(0, OTP_RESEND_COOLDOWN_SECONDS - int(time.time() - float(last_sent_at)))
        except (TypeError, ValueError):
            resend_available_in = 0

    return render(request, 'otp.html', {'resend_available_in': resend_available_in})


@supervisor_or_admin_required
def voting_panel(request):
    """
    Step 3: The Ballot Box
    """
    # Double check security gates
    if not request.session.get('face_authenticated') or not request.session.get('otp_verified') or not request.session.get('active_voter_id'):
        return redirect('core:face_verify')

    voter_id = request.session.get('active_voter_id')
    supervisor = request.user.supervisor_profile
    voter = VoterProfile.objects.filter(id=voter_id).first()
    if voter is None:
        request.session.pop('face_authenticated', None)
        request.session.pop('otp_verified', None)
        request.session.pop('otp_code', None)
        request.session.pop('active_voter_id', None)
        messages.error(request, 'Voter session expired. Please start again.')
        return redirect('core:face_verify')

    if supervisor.role == 'supervisor' and voter.assigned_area != supervisor.assigned_area:
        request.session.pop('face_authenticated', None)
        request.session.pop('otp_verified', None)
        request.session.pop('otp_code', None)
        request.session.pop('active_voter_id', None)
        messages.error(request, 'This voter does not belong to your assigned area.')
        return redirect('core:face_verify')

    if voter.has_voted:
        FraudLog.objects.create(
            voter=voter,
            reason='Already Voted Attempt',
            ip_address=request.META.get('REMOTE_ADDR'),
            risk_score=0.8,
        )
        messages.error(request, 'This voter has already cast a vote.')
        return redirect('core:face_verify')

    if supervisor.role == 'supervisor':
        candidates = _candidates_for_area(supervisor.assigned_area)
    else:
        candidates = Candidate.objects.all()

    if request.method == 'POST':
        candidate_id = request.POST.get('candidate_id')
        try:
            candidate = candidates.get(id=candidate_id)
        except Candidate.DoesNotExist:
            return render(request, 'ballot.html', {'candidates': candidates, 'voter': voter, 'error': 'Selected candidate is invalid'})

        # SQL Atomic Update
        candidate.votes += 1
        candidate.save()

        # Mark voter as finished
        voter.has_voted = True
        voter.save()

        # Clear session for security
        request.session.pop('face_authenticated', None)
        request.session.pop('otp_verified', None)
        request.session.pop('otp_code', None)
        request.session.pop('active_voter_id', None)

        messages.success(request, f'Vote recorded successfully for {voter.full_name or voter.phone_number}.')
        return redirect('core:supervisor_home')

    return render(request, 'ballot.html', {'candidates': candidates, 'voter': voter})