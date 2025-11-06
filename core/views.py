import json
from collections import OrderedDict
from datetime import timedelta

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.utils import OperationalError, ProgrammingError
from django.http import JsonResponse, HttpResponseNotAllowed
from django.views.decorators.http import require_POST
from django.utils import timezone

from .forms import RegistroForm, LoginForm, CamaraForm
from .models import Camara, ReporteDiario, Alerta, Usuario, Deteccion, DetectorConfig
from .yolo import manager as detector_manager


MANAGED_PERMISSION_CODES = [
    "view_camara",
    "add_camara",
    "change_camara",
    "delete_camara",
    "view_reportediario",
    "add_reportediario",
    "change_reportediario",
    "delete_reportediario",
    "view_alerta",
    "add_alerta",
    "change_alerta",
    "delete_alerta",
    "view_deteccion",
    "add_deteccion",
    "change_deteccion",
    "delete_deteccion",
    "view_detectorconfig",
    "change_detectorconfig",
]

ROLE_GROUP_MAP = {
    "admin": "Administrador",
    "operador": "Operador",
    "visualizador": "Visualizador",
}

GROUP_LEVEL_INFO = {
    "Administrador": {"level": "alto", "label": "Nivel de permisos Alto"},
    "Operador": {"level": "medio", "label": "Nivel de permisos Medio"},
    "Visualizador": {"level": "bajo", "label": "Nivel de permisos Bajo"},
}

PERMISSION_LEVEL_MAP = {
    "alto": {
        "add_camara",
        "change_camara",
        "delete_camara",
        "add_reportediario",
        "change_reportediario",
        "delete_reportediario",
        "add_alerta",
        "change_alerta",
        "delete_alerta",
        "add_deteccion",
        "change_deteccion",
        "delete_deteccion",
        "change_detectorconfig",
    },
    "medio": {
        "view_alerta",
    },
    "bajo": {
        "view_camara",
        "view_reportediario",
        "view_deteccion",
        "view_detectorconfig",
    },
}

PERMISSION_LEVEL_LABELS = {
    "alto": "Permisos Alto (Administrador)",
    "medio": "Permisos Medio (Operador)",
    "bajo": "Permisos Bajo (Visualizador)",
}

# ==================== VISTAS DE AUTENTICACIÓN ====================


def registro_view(request):
    """
    Vista para el registro de nuevos usuarios
    """
    if request.user.is_authenticated:
        return redirect("panel")

    if request.method == "POST":
        form = RegistroForm(request.POST)
        if form.is_valid():
            user = form.save()
            username = form.cleaned_data.get("username")
            messages.success(
                request,
                f"Cuenta creada exitosamente para {username}. ¡Ya puedes iniciar sesión!",
            )
            return redirect("login")
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f"{error}")
    else:
        form = RegistroForm()

    return render(request, "core/registrarse.html", {"form": form})


def login_view(request):
    """
    Vista para el inicio de sesión
    """
    if request.user.is_authenticated:
        return redirect("panel")

    if request.method == "POST":
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            username = form.cleaned_data.get("username")
            password = form.cleaned_data.get("password")
            user = authenticate(username=username, password=password)

            if user is not None:
                login(request, user)
                messages.success(
                    request, f"Bienvenido, {user.get_full_name() or user.username}!"
                )

                # Redirigir según el parámetro 'next' o al panel por defecto
                next_url = request.GET.get("next", "panel")
                return redirect(next_url)
            else:
                messages.error(request, "Usuario o contraseña incorrectos.")
        else:
            messages.error(request, "Usuario o contraseña incorrectos.")
    else:
        form = LoginForm()

    return render(request, "core/login.html", {"form": form})


@login_required
def logout_view(request):
    """
    Vista para cerrar sesión
    """
    logout(request)
    messages.info(request, "Has cerrado sesión exitosamente.")
    return redirect("login")


# ==================== VISTAS PRINCIPALES ====================


@login_required
@permission_required("core.view_camara", raise_exception=True)
def panel_view(request):
    """
    Vista del panel de control (Dashboard)
    Muestra las cámaras activas y su estado
    """
    camaras = Camara.objects.filter(habilitada=True)
    camaras_activas = camaras.filter(estado="activa").count()
    camaras_inactivas = camaras.filter(estado="inactiva").count()

    # Alertas recientes no leídas
    alertas_recientes = Alerta.objects.filter(leida=False).order_by("-fecha_hora")[:5]

    try:
        detector_config = DetectorConfig.get_solo()
    except (OperationalError, ProgrammingError):
        detector_config = None
    else:
        detector_manager.ensure_alignment()

    ventana_24h = timezone.now() - timedelta(hours=24)
    detecciones_recientes = Deteccion.objects.filter(fecha_hora__gte=ventana_24h)
    detecciones_totales = detecciones_recientes.count()
    detecciones_sin_casco = detecciones_recientes.filter(usa_casco=False).count()
    detecciones_con_casco = detecciones_recientes.filter(usa_casco=True).count()
    ultimas_detecciones = (
        detecciones_recientes.select_related("camara").order_by("-fecha_hora")[:5]
    )

    context = {
        "camaras": camaras,
        "total_camaras": camaras.count(),
        "camaras_activas": camaras_activas,
        "camaras_inactivas": camaras_inactivas,
        "alertas_recientes": alertas_recientes,
        "detecciones_total_24h": detecciones_totales,
        "detecciones_con_casco_24h": detecciones_con_casco,
        "detecciones_sin_casco_24h": detecciones_sin_casco,
        "ultimas_detecciones": ultimas_detecciones,
        "detector_config": detector_config,
        "detector_running": detector_manager.is_running() if detector_config else False,
    }

    return render(request, "core/panel.html", context)


@login_required
@permission_required("core.view_camara", raise_exception=True)
def camaras_view(request):
    """
    Vista de gestión de cámaras
    RF-05, RF-06, RF-07
    """
    camaras = Camara.objects.all().order_by("numero")

    # Búsqueda
    buscar = request.GET.get("buscar", "")
    if buscar:
        camaras = camaras.filter(nombre__icontains=buscar)

    context = {
        "camaras": camaras,
        "buscar": buscar,
    }

    return render(request, "core/camaras.html", context)


@login_required
@permission_required("core.view_reportediario", raise_exception=True)
def reportes_view(request):
    """
    Vista de reportes y estadísticas
    RF-08, RF-09
    """
    # Filtros
    fecha_inicio = request.GET.get("fecha_inicio")
    fecha_fin = request.GET.get("fecha_fin")
    camara_id = request.GET.get("camara")

    reportes = ReporteDiario.objects.all().order_by("-fecha")

    if fecha_inicio:
        reportes = reportes.filter(fecha__gte=fecha_inicio)
    if fecha_fin:
        reportes = reportes.filter(fecha__lte=fecha_fin)
    if camara_id:
        reportes = reportes.filter(camara_id=camara_id)

    camaras = Camara.objects.filter(habilitada=True)

    context = {
        "reportes": reportes,
        "camaras": camaras,
        "fecha_inicio": fecha_inicio,
        "fecha_fin": fecha_fin,
        "camara_seleccionada": camara_id,
    }

    return render(request, "core/reporte.html", context)


@login_required
@permission_required("core.add_camara", raise_exception=True)
def agregar_camara_view(request):
    """
    Vista para agregar una nueva cámara
    """
    if request.method == "POST":
        form = CamaraForm(request.POST)
        if form.is_valid():
            camara = form.save(commit=False)
            camara.usuario_creador = request.user
            camara.save()
            messages.success(request, f'Cámara "{camara.nombre}" creada exitosamente.')
            return redirect("camaras")
        else:
            messages.error(request, "Por favor corrige los errores en el formulario.")
    else:
        form = CamaraForm()

    return render(request, "core/agregar.html", {"form": form})


@login_required
@permission_required("core.change_camara", raise_exception=True)
def editar_camara_view(request, numero):
    """
    Vista para editar una cámara existente
    """
    camara = get_object_or_404(Camara, numero=numero)
    if request.method == "POST":
        form = CamaraForm(request.POST, instance=camara)
        if form.is_valid():
            form.save()
            messages.success(
                request, f'Cámara "{camara.nombre}" actualizada exitosamente.'
            )
            return redirect("camaras")
        else:
            messages.error(request, "Por favor corrige los errores en el formulario.")
    else:
        form = CamaraForm(instance=camara)

    return render(request, "core/editar.html", {"form": form, "camara": camara})


@login_required
@permission_required("core.delete_camara", raise_exception=True)
def eliminar_camara_view(request, numero):
    """
    Vista para eliminar una cámara
    """
    camara = get_object_or_404(Camara, numero=numero)

    if request.method == "POST":
        nombre = camara.nombre
        camara.delete()
        messages.success(request, f'Cámara "{nombre}" eliminada exitosamente.')
    else:
        messages.info(
            request, "La eliminación debe realizarse mediante el botón correspondiente."
        )
    return redirect("camaras")


@login_required
@permission_required("core.view_camara", raise_exception=True)
def detectar_camara_view(request, numero):
    """Ejecuta el modelo YOLOv8 sobre una cámara basada en archivo de video."""

    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    camara = get_object_or_404(Camara, numero=numero)

    if not request.user.has_perm("core.add_deteccion"):
        messages.error(request, "No cuentas con permisos para ejecutar el detector IA.")
        return redirect("panel")

    if camara.tipo_fuente != "archivo" or not camara.archivo_video:
        messages.error(
            request,
            "La cámara seleccionada no tiene un archivo de video local para procesar.",
        )
        return redirect("panel")

    try:
        max_frames = int(request.POST.get("max_frames")) if request.POST.get("max_frames") else 200
    except ValueError:
        max_frames = 200
        messages.warning(
            request,
            "El número de frames proporcionado no es válido. Se utilizará el valor por defecto (200).",
        )
    else:
        if max_frames <= 0:
            max_frames = 200
            messages.warning(
                request,
                "El número de frames debe ser mayor a cero. Se utilizará el valor por defecto (200).",
            )

    save_media = request.POST.get("save_media") == "1"

    try:
        from .yolo.pipeline import DetectorError, run_detector_for_camera

        summary = run_detector_for_camera(
            camara,
            max_frames=max_frames,
            vid_stride=5,
            save_media=save_media,
        )
    except DetectorError as exc:
        messages.error(request, str(exc))
    except Exception:
        messages.error(
            request,
            "Ocurrió un error inesperado al ejecutar el detector. Revisa la consola para más detalles.",
        )
    else:
        messages.success(
            request,
            (
                f"Detección completada: {summary.detections_total} resultados ("
                f"sin casco: {summary.detections_without_helmet}, con casco: {summary.detections_with_helmet})."
            ),
        )
        if summary.saved_media_path:
            messages.info(
                request,
                f"Archivos anotados guardados en: {summary.saved_media_path}",
            )

    return redirect("panel")


@login_required
@permission_required("core.change_detectorconfig", raise_exception=True)
def detector_control_view(request):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    config = DetectorConfig.get_solo()
    action = request.POST.get("action")

    if action == "start":
        try:
            max_frames = int(request.POST.get("max_frames", config.max_frames))
            vid_stride = int(request.POST.get("vid_stride", config.vid_stride))
            intervalo = int(request.POST.get("intervalo_segundos", config.intervalo_segundos))
        except (TypeError, ValueError):
            messages.error(request, "Los valores numéricos proporcionados no son válidos.")
            return redirect("panel")

        max_frames = max(1, min(max_frames, 2000))
        vid_stride = max(1, min(vid_stride, 30))
        intervalo = max(5, min(intervalo, 3600))

        config.max_frames = max_frames
        config.vid_stride = vid_stride
        config.intervalo_segundos = intervalo
        config.guardar_anotaciones = request.POST.get("guardar_anotaciones") == "1"
        config.activo = True
        config.save()

        detector_manager.start()
        messages.success(
            request,
            "Detección continua activada. El servicio procesará automáticamente las cámaras con video local.",
        )
    elif action == "stop":
        config.activo = False
        config.save(update_fields=["activo", "actualizado"])
        detector_manager.stop()
        messages.info(request, "Se detuvo la detección continua.")
    else:
        messages.error(request, "Acción no reconocida para el detector.")

    return redirect("panel")


@login_required
def usuarios_view(request):
    """Panel para que superusuarios gestionen roles y permisos de cuentas."""
    if not request.user.is_superuser:
        raise PermissionDenied

    usuarios = list(
        Usuario.objects.all()
        .prefetch_related("groups", "user_permissions")
        .order_by("username")
    )
    for usuario in usuarios:
        usuario.effective_perms = usuario.get_all_permissions()

    grupos = Group.objects.all().order_by("name")
    permisos = (
        Permission.objects.filter(
            codename__in=MANAGED_PERMISSION_CODES, content_type__app_label="core"
        )
        .select_related("content_type")
        .order_by("name")
    )

    permission_sections = OrderedDict((level, []) for level in ["alto", "medio", "bajo"])
    for permiso in permisos:
        level = next(
            (
                level_key
                for level_key, code_set in PERMISSION_LEVEL_MAP.items()
                if permiso.codename in code_set
            ),
            "medio",
        )
        permission_sections[level].append(permiso)

    permission_section_data = [
        {
            "level": level,
            "label": PERMISSION_LEVEL_LABELS.get(level, level.title()),
            "permisos": perms,
        }
        for level, perms in permission_sections.items()
    ]

    usuarios_payload = []
    for usuario in usuarios:
        full_name = (usuario.get_full_name() or "").strip()
        usuarios_payload.append(
            {
                "id": usuario.id,
                "username": usuario.username,
                "full_name": full_name,
                "email": usuario.email or "",
                "rol": usuario.rol,
                "groups": list(usuario.groups.values_list("name", flat=True)),
                "permissions": sorted(usuario.effective_perms),
                "is_superuser": usuario.is_superuser,
            }
        )

    group_permissions_map = {
        group.name: sorted(
            group.permissions.filter(content_type__app_label="core").values_list(
                "codename", flat=True
            )
        )
        for group in grupos
    }

    context = {
        "usuarios": usuarios,
        "grupos": grupos,
    "permission_sections": permission_section_data,
        "rol_choices": Usuario.ROLES,
        "usuarios_json": json.dumps(usuarios_payload, cls=DjangoJSONEncoder),
        "group_permissions_json": json.dumps(group_permissions_map, cls=DjangoJSONEncoder),
        "role_group_json": json.dumps(ROLE_GROUP_MAP, cls=DjangoJSONEncoder),
        "group_level_json": json.dumps(GROUP_LEVEL_INFO, cls=DjangoJSONEncoder),
    }
    return render(request, "core/usuarios.html", context)


@login_required
@require_POST
def actualizar_usuario_permisos_view(request):
    """Actualiza rol, grupos y permisos de un usuario mediante llamada AJAX."""
    if not request.user.is_superuser:
        raise PermissionDenied

    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse(
            {"success": False, "message": "No se pudo procesar la solicitud."},
            status=400,
        )

    user_id = payload.get("user_id")
    rol = payload.get("rol")
    grupos_nombres = payload.get("groups", [])
    permisos_codenames = payload.get("permissions", [])

    valid_roles = {choice[0] for choice in Usuario.ROLES}
    if rol not in valid_roles:
        return JsonResponse({"success": False, "message": "Rol inválido."}, status=400)

    usuario_objetivo = get_object_or_404(Usuario, pk=user_id)

    grupos = list(Group.objects.filter(name__in=grupos_nombres))
    if len(grupos) != len(set(grupos_nombres)):
        return JsonResponse(
            {"success": False, "message": "Uno de los grupos seleccionados no existe."},
            status=400,
        )

    permisos = list(
        Permission.objects.filter(
            codename__in=permisos_codenames, content_type__app_label="core"
        )
    )
    if len(permisos) != len(set(permisos_codenames)):
        return JsonResponse(
            {
                "success": False,
                "message": "Uno de los permisos seleccionados no es válido.",
            },
            status=400,
        )

    with transaction.atomic():
        usuario_objetivo.rol = rol
        usuario_objetivo.is_staff = usuario_objetivo.is_superuser or rol == "admin"
        usuario_objetivo.save(update_fields=["rol", "is_staff"])
        usuario_objetivo.groups.set(grupos)
        usuario_objetivo.user_permissions.set(permisos)

    return JsonResponse(
        {
            "success": True,
            "message": f"Permisos actualizados para {usuario_objetivo.username}.",
            "data": {
                "rol": usuario_objetivo.get_rol_display(),
                "groups": [group.name for group in grupos],
                "permissions": [perm.codename for perm in permisos],
            },
        }
    )
