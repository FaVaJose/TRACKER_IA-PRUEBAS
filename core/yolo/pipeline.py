"""Canalización de ejecución de YOLOv8 integrada con modelos de la app."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Optional

from django.conf import settings
from django.utils import timezone

from .service import YoloService
from ..models import Alerta, Camara, Deteccion


class DetectorError(RuntimeError):
    """Error específico para fallos durante la ejecución de detección."""


@dataclass(slots=True)
class DetectorSummary:
    """Resumen de una ejecución de detección."""

    frames_processed: int = 0
    detections_total: int = 0
    detections_with_helmet: int = 0
    detections_without_helmet: int = 0
    saved_media_path: Optional[Path] = None

    @property
    def has_detections(self) -> bool:
        return self.detections_total > 0


def _resolve_camera_source(camara: Camara) -> Path:
    if camara.tipo_fuente != "archivo" or not camara.archivo_video:
        raise DetectorError(
            "Solo se pueden procesar cámaras configuradas con un archivo de video local."
        )

    relative_path = Path(camara.archivo_video)
    base_static = Path(settings.BASE_DIR) / "static"
    if relative_path.is_absolute():
        source_path = relative_path
    else:
        source_path = base_static / relative_path

    if not source_path.exists():
        raise DetectorError(
            f"El archivo de video configurado para la cámara '{camara.nombre}' no existe: {source_path}"
        )
    return source_path


def run_detector_for_camera(
    camara: Camara,
    *,
    source_override: Optional[str | Path] = None,
    max_frames: Optional[int] = 200,
    vid_stride: int = 5,
    save_media: bool = False,
    weights_path: Optional[str | Path] = None,
    confidence: Optional[float] = None,
    imgsz: Optional[int] = None,
) -> DetectorSummary:
    """Ejecuta la detección para una cámara y persiste resultados."""

    source_path = Path(source_override) if source_override else _resolve_camera_source(camara)

    config = getattr(settings, "YOLO_CONFIG", {})
    helmet_classes = set(config.get("helmet_classes", set()))
    no_helmet_classes = set(config.get("no_helmet_classes", set()))
    relevant_classes = helmet_classes | no_helmet_classes

    if not relevant_classes:
        raise DetectorError("No se han definido las clases relevantes en YOLO_CONFIG.")

    service = YoloService(weights_path=weights_path, device=None, confidence=confidence, imgsz=imgsz)
    missing_classes = service.ensure_classes_available(relevant_classes)
    if missing_classes:
        raise DetectorError(
            "Las siguientes clases no existen en el modelo cargado: "
            + ", ".join(sorted(missing_classes))
            + ". Entrena el modelo con tu dataset para habilitar la detección específica de cascos."
        )

    summary = DetectorSummary()
    last_save_dir: Optional[Path] = None

    run_label = f"camara_{camara.numero}_{timezone.now().strftime('%Y%m%d%H%M%S')}"

    for frame_index, result in service.predict_stream(
        source_path,
        save_media=save_media,
        name=run_label,
        vid_stride=vid_stride,
        max_frames=max_frames,
    ):
        summary.frames_processed += 1
        detections = service.extract_detections(result)
        if not detections:
            continue

        summary.detections_total += len(detections)
        last_save_dir = Path(result.save_dir) if save_media else last_save_dir

        for detection in detections:
            class_name = detection.class_name.lower()
            if class_name not in relevant_classes:
                continue

            usa_casco = class_name in helmet_classes
            if usa_casco:
                summary.detections_with_helmet += 1
            else:
                summary.detections_without_helmet += 1

            deteccion_obj = Deteccion.objects.create(
                camara=camara,
                fecha_hora=timezone.now(),
                usa_casco=usa_casco,
                confianza=Decimal(f"{detection.confidence * 100:.2f}"),
            )

            if not usa_casco:
                Alerta.objects.create(
                    tipo="infraccion",
                    prioridad="alta",
                    camara=camara,
                    deteccion=deteccion_obj,
                    mensaje=(
                        f"Motociclista sin casco detectado en {camara.nombre} (clase: {detection.class_name})."
                    ),
                )

    summary.saved_media_path = last_save_dir
    return summary


def run_detector_for_source(
    source: str | Path,
    *,
    max_frames: Optional[int] = 200,
    vid_stride: int = 5,
    save_media: bool = False,
    weights_path: Optional[str | Path] = None,
    confidence: Optional[float] = None,
    imgsz: Optional[int] = None,
) -> DetectorSummary:
    """Ejecuta detección sobre una fuente arbitraria sin persistir en BD."""

    config = getattr(settings, "YOLO_CONFIG", {})
    helmet_classes = set(config.get("helmet_classes", set()))
    no_helmet_classes = set(config.get("no_helmet_classes", set()))
    relevant_classes = helmet_classes | no_helmet_classes

    service = YoloService(weights_path=weights_path, device=None, confidence=confidence, imgsz=imgsz)
    missing_classes = service.ensure_classes_available(relevant_classes)
    if missing_classes:
        raise DetectorError(
            "Las siguientes clases no existen en el modelo cargado: "
            + ", ".join(sorted(missing_classes))
            + ". Entrena el modelo con tu dataset para habilitar la detección específica de cascos."
        )

    summary = DetectorSummary()
    last_save_dir: Optional[Path] = None

    for frame_index, result in service.predict_stream(
        source,
        save_media=save_media,
        vid_stride=vid_stride,
        max_frames=max_frames,
        name="ad_hoc",
    ):
        summary.frames_processed += 1
        detections = service.extract_detections(result)
        if not detections:
            continue

        summary.detections_total += len(detections)
        last_save_dir = Path(result.save_dir) if save_media else last_save_dir

        for detection in detections:
            class_name = detection.class_name.lower()
            if class_name in helmet_classes:
                summary.detections_with_helmet += 1
            elif class_name in no_helmet_classes:
                summary.detections_without_helmet += 1

    summary.saved_media_path = last_save_dir
    return summary
