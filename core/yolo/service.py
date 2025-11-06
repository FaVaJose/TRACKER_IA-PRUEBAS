"""Servicios utilitarios para interactuar con modelos YOLOv8."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Optional

from django.conf import settings
from ultralytics import YOLO


@dataclass(slots=True)
class BoundingBox:
    """Representa una caja delimitadora en formato XYXY."""

    x1: float
    y1: float
    x2: float
    y2: float


@dataclass(slots=True)
class DetectionResult:
    """Resultado individual de detección de un objeto."""

    class_id: int
    class_name: str
    confidence: float
    bounding_box: BoundingBox
    frame_id: Optional[int] = None


class YoloService:
    """Encapsula operaciones comunes con modelos YOLOv8."""

    def __init__(
        self,
        *,
        weights_path: Optional[str | Path] = None,
        device: Optional[str] = None,
        confidence: Optional[float] = None,
        imgsz: Optional[int] = None,
    ) -> None:
        config = getattr(settings, "YOLO_CONFIG", {})
        self.base_dir = Path(settings.BASE_DIR)
        self.data_yaml = Path(config.get("data_yaml", self.base_dir / "data" / "data.yaml"))
        self.weights_dir = Path(config.get("weights_dir", self.base_dir / "core" / "yolo" / "weights"))
        self.weights_dir.mkdir(parents=True, exist_ok=True)

        explicit_weights = Path(weights_path) if weights_path else None
        if explicit_weights and not explicit_weights.is_absolute():
            explicit_weights = self.weights_dir / explicit_weights
        if explicit_weights and not explicit_weights.exists():
            raise FileNotFoundError(f"No se encontró el archivo de pesos: {explicit_weights}")

        configured_value = config.get("trained_weights", self.weights_dir / "best.pt")
        configured_weights = Path(configured_value)
        if not configured_weights.is_absolute():
            configured_weights = self.weights_dir / configured_weights

        default_value = config.get("default_model", self.weights_dir / "yolov8n.pt")
        default_weights = Path(default_value)
        if not default_weights.is_absolute():
            default_weights = self.weights_dir / default_weights

        if explicit_weights and explicit_weights.exists():
            self.weights_path = explicit_weights
        elif configured_weights.exists():
            self.weights_path = configured_weights
        else:
            self.weights_path = default_weights

        self.device = device or config.get("device", "cpu")
        self.confidence = confidence if confidence is not None else config.get("confidence", 0.35)
        self.imgsz = imgsz or config.get("image_size", 640)

        # Cargar modelo (descarga automática si no existe localmente)
        self.model = YOLO(str(self.weights_path))
        self.names = self._normalise_names(self.model.names)

    @staticmethod
    def _normalise_names(raw_names: dict | list) -> dict[int, str]:
        if isinstance(raw_names, dict):
            return {int(idx): str(name) for idx, name in raw_names.items()}
        return {int(idx): str(name) for idx, name in enumerate(raw_names)}

    def ensure_classes_available(self, required: Iterable[str]) -> list[str]:
        """Devuelve las clases faltantes del modelo cargado."""

        available = {name.lower() for name in self.names.values()}
        missing = [name for name in required if name.lower() not in available]
        return missing

    def predict_stream(
        self,
        source: str | Path,
        *,
        save_media: bool = False,
        name: str = "prediction",
        vid_stride: int = 1,
        max_frames: Optional[int] = None,
        **extra_kwargs,
    ) -> Iterator[tuple[int, "YOLO"]]:  # type: ignore[name-defined]
        """Genera resultados frame a frame para la fuente indicada."""

        project_dir = self.weights_dir / "runs"
        project_dir.mkdir(parents=True, exist_ok=True)

        predict_kwargs = {
            "source": str(source),
            "conf": self.confidence,
            "device": self.device,
            "imgsz": self.imgsz,
            "vid_stride": vid_stride,
            "stream": True,
            "save": save_media,
            "project": str(project_dir),
            "name": name,
            "verbose": False,
        }
        predict_kwargs.update(extra_kwargs)

        frame_index = 0
        for result in self.model.predict(**predict_kwargs):
            frame_index += 1
            if max_frames is not None and frame_index > max_frames:
                break
            yield frame_index, result

    def extract_detections(self, result) -> list[DetectionResult]:
        """Convierte un resultado YOLO en una lista de detecciones estructuradas."""

        detections: list[DetectionResult] = []
        boxes = getattr(result, "boxes", None)
        if boxes is None or len(boxes) == 0:
            return detections

        class_ids = boxes.cls.tolist()
        confidences = boxes.conf.tolist()
        coordinates = boxes.xyxy.tolist()

        for class_id, conf, xyxy in zip(class_ids, confidences, coordinates):
            idx = int(class_id)
            detections.append(
                DetectionResult(
                    class_id=idx,
                    class_name=self.names.get(idx, str(idx)),
                    confidence=float(conf),
                    bounding_box=BoundingBox(*map(float, xyxy)),
                    frame_id=getattr(result, "frame", None),
                )
            )
        return detections

    def train(
        self,
        *,
        data_yaml: Optional[str | Path] = None,
        epochs: int = 50,
        imgsz: Optional[int] = None,
        batch: int = -1,
        name: str = "helmet_train",
        **extra_kwargs,
    ):
        """Entrena el modelo utilizando el dataset configurado."""

        import shutil

        dataset_path = Path(data_yaml) if data_yaml else self.data_yaml
        if not dataset_path.exists():
            raise FileNotFoundError(f"No se encuentra el archivo data.yaml: {dataset_path}")

        project_dir = self.weights_dir / "runs"
        project_dir.mkdir(parents=True, exist_ok=True)

        train_kwargs = {
            "data": str(dataset_path),
            "epochs": epochs,
            "imgsz": imgsz or self.imgsz,
            "batch": batch,
            "project": str(project_dir),
            "name": name,
            "device": self.device,
        }
        train_kwargs.update(extra_kwargs)

        results = self.model.train(**train_kwargs)
        best_weights = Path(results.save_dir) / "weights" / "best.pt"
        if best_weights.exists():
            destination = self.weights_dir / "best.pt"
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(best_weights, destination)
            self.weights_path = destination
            self.model = YOLO(str(destination))
            self.names = self._normalise_names(self.model.names)
        return results
