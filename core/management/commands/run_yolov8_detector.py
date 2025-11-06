"""Comando para ejecutar el detector YOLOv8 y registrar resultados."""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from core.models import Camara
from core.yolo.pipeline import (
    DetectorError,
    run_detector_for_camera,
    run_detector_for_source,
)


class Command(BaseCommand):
    help = "Ejecuta el detector YOLOv8 para una cámara registrada o una fuente arbitraria."

    def add_arguments(self, parser):
        parser.add_argument(
            "--camera",
            type=int,
            help="Número de cámara a procesar. Debe tener un archivo de video configurado.",
        )
        parser.add_argument(
            "--source",
            type=str,
            help="Ruta o URL de un recurso a procesar manualmente (no persiste en BD).",
        )
        parser.add_argument(
            "--max-frames",
            type=int,
            default=200,
            dest="max_frames",
            help="Máximo de frames a procesar (200 por defecto).",
        )
        parser.add_argument(
            "--vid-stride",
            type=int,
            default=5,
            dest="vid_stride",
            help="Procesa un frame cada N (por defecto 5).",
        )
        parser.add_argument(
            "--save-media",
            action="store_true",
            help="Guarda los fotogramas anotados en disco (runs/).",
        )
        parser.add_argument(
            "--weights",
            type=str,
            help="Ruta a pesos custom (.pt). Si se omite se usan los configurados.",
        )
        parser.add_argument(
            "--confidence",
            type=float,
            help="Umbral de confianza para filtrar detecciones.",
        )
        parser.add_argument(
            "--imgsz",
            type=int,
            help="Resolución de inferencia. Si no se indica se usa el valor por defecto.",
        )

    def handle(self, *args, **options):
        camera_number = options.get("camera")
        source = options.get("source")
        max_frames = options.get("max_frames")
        vid_stride = options.get("vid_stride")
        save_media = options.get("save_media")
        weights = options.get("weights")
        confidence = options.get("confidence")
        imgsz = options.get("imgsz")

        if not camera_number and not source:
            raise CommandError("Debes indicar --camera o --source para ejecutar el detector.")

        if camera_number:
            try:
                camara = Camara.objects.get(numero=camera_number)
            except Camara.DoesNotExist as exc:
                raise CommandError(f"No se encontró la cámara con número {camera_number}.") from exc

            try:
                summary = run_detector_for_camera(
                    camara,
                    source_override=Path(source) if source else None,
                    max_frames=max_frames,
                    vid_stride=vid_stride,
                    save_media=save_media,
                    weights_path=weights,
                    confidence=confidence,
                    imgsz=imgsz,
                )
            except DetectorError as exc:
                raise CommandError(str(exc)) from exc

            self.stdout.write(
                self.style.SUCCESS(
                    (
                        f"Detección finalizada. Frames procesados: {summary.frames_processed}. "
                        f"Detecciones totales: {summary.detections_total} (sin casco: {summary.detections_without_helmet}, "
                        f"con casco: {summary.detections_with_helmet})."
                    )
                )
            )
            if summary.saved_media_path:
                self.stdout.write(f"Resultados anotados en: {summary.saved_media_path}")
            return

        # Ejecución ad-hoc sin persistir
        try:
            summary = run_detector_for_source(
                source,
                max_frames=max_frames,
                vid_stride=vid_stride,
                save_media=save_media,
                weights_path=weights,
                confidence=confidence,
                imgsz=imgsz,
            )
        except DetectorError as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            self.style.SUCCESS(
                (
                    f"Detección completada (fuente libre). Frames: {summary.frames_processed}. "
                    f"Detecciones: {summary.detections_total} (sin casco: {summary.detections_without_helmet}, "
                    f"con casco: {summary.detections_with_helmet})."
                )
            )
        )
        if summary.saved_media_path:
            self.stdout.write(f"Resultados anotados en: {summary.saved_media_path}")
