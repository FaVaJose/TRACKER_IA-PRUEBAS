"""Comando para entrenar el modelo YOLOv8 con la configuración del proyecto."""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from core.yolo.service import YoloService


class Command(BaseCommand):
    help = "Entrena el modelo YOLOv8 utilizando el dataset definido en data/data.yaml."

    def add_arguments(self, parser):
        parser.add_argument(
            "--data",
            type=str,
            help="Ruta al archivo data.yaml. Por defecto se usa el configurado en settings.YOLO_CONFIG.",
        )
        parser.add_argument(
            "--epochs",
            type=int,
            default=50,
            help="Cantidad de épocas de entrenamiento (por defecto 50).",
        )
        parser.add_argument(
            "--imgsz",
            type=int,
            help="Resolución de entrada. Si no se especifica se utilizará la del settings.",
        )
        parser.add_argument(
            "--batch",
            type=int,
            default=-1,
            help="Tamaño de batch. Usa -1 para el valor automático de Ultralytics.",
        )
        parser.add_argument(
            "--weights",
            type=str,
            help="Ruta a los pesos base (.pt) para fine-tuning. Si se omite se usan los configurados.",
        )
        parser.add_argument(
            "--name",
            type=str,
            default="helmet_train",
            help="Nombre del experimento para la carpeta de resultados.",
        )
        parser.add_argument(
            "--device",
            type=str,
            help="Dispositivo a utilizar (por ejemplo 'cpu' o 'cuda:0').",
        )

    def handle(self, *args, **options):
        data_path = options.get("data")
        epochs = options.get("epochs")
        imgsz = options.get("imgsz")
        batch = options.get("batch")
        weights = options.get("weights")
        name = options.get("name")
        device = options.get("device")

        try:
            service = YoloService(weights_path=weights, device=device)
            results = service.train(
                data_yaml=Path(data_path) if data_path else None,
                epochs=epochs,
                imgsz=imgsz,
                batch=batch,
                name=name,
            )
        except Exception as exc:  # pylint: disable=broad-except
            raise CommandError(str(exc)) from exc

        save_dir = Path(results.save_dir)
        self.stdout.write(self.style.SUCCESS("Entrenamiento finalizado correctamente."))
        self.stdout.write(f"Directorio del experimento: {save_dir}")
        self.stdout.write(f"Pesos finales: {service.weights_path}")
