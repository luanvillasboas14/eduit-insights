"""Conversao pixel da captura -> coordenadas CSS dentro do canvas."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CanvasClickPoint:
    shot_x: float
    shot_y: float
    css_x: float
    css_y: float


def shot_to_css(
    shot_x: float,
    shot_y: float,
    *,
    shot_width: int,
    shot_height: int,
    css_width: float,
    css_height: float,
) -> CanvasClickPoint:
    if shot_width <= 0 or shot_height <= 0:
        raise ValueError("captura vazia")
    css_x = shot_x * (css_width / shot_width)
    css_y = shot_y * (css_height / shot_height)
    return CanvasClickPoint(shot_x=shot_x, shot_y=shot_y, css_x=css_x, css_y=css_y)


def points_stable(a: CanvasClickPoint, b: CanvasClickPoint, max_delta_px: float = 18.0) -> bool:
    dx = abs(a.css_x - b.css_x)
    dy = abs(a.css_y - b.css_y)
    return dx <= max_delta_px and dy <= max_delta_px
