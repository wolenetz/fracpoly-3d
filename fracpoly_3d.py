# create a 3D part with a fractional polygonal web

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import build123d as bd
from ocp_vscode import show  # For rapid debugging for now
from ruamel.yaml import YAML, CommentedMap

import yaml_util


@dataclass
class RectangleBounds:
    width: float = 140
    height: float = 140 * 3.0 / 4  # nostalgia: apple ][ physical screen aspect ratio
    type: Literal["rectangle"] = "rectangle"


@dataclass
class EllipseBounds:  # TODO impl
    majorAxis: float = 140
    minorAxis: float = 140 * 3.0 / 4  # nostalgia: apple ][ physical screen aspect ratio
    type: Literal["ellipse"] = "ellipse"


BoundsMode = RectangleBounds | EllipseBounds

# TODO impl bounce
BoundaryBehavior = Literal["clip", "modwrap", "bounce", "none"]


@dataclass
class PolyConfig:
    name: str = "default"
    boundsMode: BoundsMode = field(default_factory=EllipseBounds)
    boundaryBehavior: BoundaryBehavior = "modwrap"
    includeFrame: bool = True
    frameThickness: float = 2.0
    lineThickness: float = 0.8
    modelHeight: float = 3.0
    polySides: float = 400
    polyRadius: float = 80
    maxPoints: int = 400
    epsilon: float = (
        math.pi / 1000
    )  # tolerance for "returned to start" detection, and for boundary intersection math


def load_or_create_config(config_path: Path) -> tuple[PolyConfig, CommentedMap]:
    yaml = YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)

    if not config_path.exists():
        # 1. Instantiate default config
        default_cfg = PolyConfig()
        raw_map = yaml_util.sync_to_map(default_cfg, CommentedMap())

        # Optional: Add top-level header comments to the generated file
        raw_map.yaml_set_start_comment("Auto-generated default configuration")
        raw_map.yaml_set_comment_before_after_key(
            "boundsMode", before="\nBoundary type (rectangle, ellipse, ...)"
        )
        raw_map.yaml_set_comment_before_after_key(
            "maxPoints",
            before="\n3d model generation (OCP engine) slows as this increases",
        )

        # 2. Write to disk
        config_path.parent.mkdir(parents=True, exist_ok=True)
        with config_path.open("w", encoding="utf-8") as f:
            yaml.dump(raw_map, f)

        return default_cfg, raw_map

    # Load existing file
    with config_path.open("r", encoding="utf-8") as f:
        raw_map = yaml.load(f) or CommentedMap()

    return yaml_util.load_dataclass(PolyConfig, raw_map), raw_map


def traceRayInEllipse(  # noqa: PLR0915, PLR0917
    p0: Sequence[float],
    p1: Sequence[float],
    majorAxis: float,
    minorAxis: float,
    bounce: bool = True,
    maxBounces: int = 100,
    eps: float = 1e-12,
) -> dict[str, Any]:
    """Traces a ray from p0 (inside or on ellipse) toward p1 inside an axis-aligned

    ellipse spanning [0, majorAxis] x [0, minorAxis].
    """
    x0, y0 = float(p0[0]), float(p0[1])
    x1, y1 = float(p1[0]), float(p1[1])

    dx = x1 - x0
    dy = y1 - y0
    remainingLength = math.hypot(dx, dy)

    if remainingLength < eps:
        return {
            "hit": False,
            "firstHitPoint": None,
            "points": [(x0, y0)],
            "bounces": [],
            "totalLength": 0.0,
        }

    dirX = dx / remainingLength
    dirY = dy / remainingLength

    currX, currY = x0, y0
    points: list[tuple[float, float]] = [(currX, currY)]
    bounces: list[dict[str, Any]] = []
    totalTraveled = 0.0
    onPerimeter = False
    iterations = maxBounces if bounce else 1

    for _ in range(iterations):
        if remainingLength <= eps:
            break

        # Map current point and unit direction to unit-circle space
        q0x = (2.0 * currX / majorAxis) - 1.0
        q0y = (2.0 * currY / minorAxis) - 1.0
        dqx = 2.0 * dirX / majorAxis
        dqy = 2.0 * dirY / minorAxis

        a = dqx * dqx + dqy * dqy
        b = 2.0 * (q0x * dqx + q0y * dqy)
        c = 0.0 if onPerimeter else (q0x * q0x + q0y * q0y) - 1.0

        # Clamp tiny positive c if p0 started on the perimeter
        if not onPerimeter and 0.0 < c < eps:
            c = 0.0

        disc = max(0.0, b * b - 4.0 * a * c)
        distToHit = (-b + math.sqrt(disc)) / (2.0 * a)

        # Destination reached before hitting the wall
        if distToHit > remainingLength + eps:
            endX = currX + dirX * remainingLength
            endY = currY + dirY * remainingLength
            points.append((endX, endY))
            totalTraveled += remainingLength
            remainingLength = 0.0
            break

        # Hit occurs at or before remainingLength
        hitX = currX + dirX * distToHit
        hitY = currY + dirY * distToHit
        points.append((hitX, hitY))
        totalTraveled += distToHit
        remainingLength -= distToHit

        # Compute outward world-space unit normal at (hitX, hitY)
        nx = (2.0 * hitX - majorAxis) / (majorAxis * majorAxis)
        ny = (2.0 * hitY - minorAxis) / (minorAxis * minorAxis)
        nLen = math.hypot(nx, ny)
        nx /= nLen
        ny /= nLen

        # Reflect direction across normal: r = d - 2*(d·n)*n
        dot = dirX * nx + dirY * ny
        refX = dirX - 2.0 * dot * nx
        refY = dirY - 2.0 * dot * ny
        rLen = math.hypot(refX, refY)
        refX /= rLen
        refY /= rLen

        angleRad = math.atan2(refY, refX)
        bounces.append(
            {
                "hitPoint": (hitX, hitY),
                "reflectedDir": (refX, refY),
                "reflectedAngleRad": angleRad,
                "reflectedAngleDeg": math.degrees(angleRad),
            }
        )

        if not bounce:
            break

        currX, currY = hitX, hitY
        dirX, dirY = refX, refY
        onPerimeter = True

    firstHitPoint = bounces[0]["hitPoint"] if bounces else None

    return {
        "hit": len(bounces) > 0,
        "firstHitPoint": firstHitPoint,
        "points": points,
        "bounces": bounces,
        "totalLength": totalTraveled,
    }


# Generate the points for the line segments
def genPoints2D(cfg: PolyConfig) -> list[tuple[float, float]]:  # noqa: PLR0912, PLR0915
    match cfg.boundsMode:
        case RectangleBounds(width, height):
            modelX, modelY = width, height

        case EllipseBounds(majorAxis, minorAxis):
            modelX, modelY = majorAxis, minorAxis

    maxPoints = cfg.maxPoints
    polySides = cfg.polySides
    polyRadius = cfg.polyRadius
    boundaryBehavior = cfg.boundaryBehavior
    epsilon = cfg.epsilon

    angle = 0.0
    twoPi = 2 * math.pi
    increment = twoPi / polySides
    polyPoints = []
    count = 0

    while count < maxPoints:
        count += 1
        x = (modelX / 2.0) + polyRadius * math.cos(angle)
        y = (modelY / 2.0) + polyRadius * math.sin(angle)
        match cfg.boundsMode:
            case RectangleBounds():
                if boundaryBehavior == "modwrap":
                    # Silly, but this was my applesoft logic... :)
                    while x < 0:
                        x += modelX
                    while x > modelX:
                        x -= modelX
                    while y < 0:
                        y += modelY
                    while y > modelY:
                        y -= modelY
                # TODO impl rectangular bounce
            case EllipseBounds():
                if boundaryBehavior == "modwrap":
                    # Find the min/max X and Y values relative to the where the line
                    # from the previous point would intersect the ellipse. Then modwrap
                    # using those bounds.
                    if count == 1:
                        # First point must be at angle 0. Simple math.
                        while x > modelX:
                            x -= modelX
                    else:
                        clipResult = traceRayInEllipse(
                            p0=polyPoints[-1],
                            p1=(x, y),
                            majorAxis=modelX,
                            minorAxis=modelY,
                            bounce=False,
                        )
                        if clipResult["hit"]:
                            hit = clipResult["firstHitPoint"]
                            cx = modelX / 2.0
                            cy = modelY / 2.0
                            if hit[0] > modelX / 2.0:
                                maxX = hit[0]
                                minX = modelX - maxX
                            else:
                                minX = hit[0]
                                maxX = modelX - minX
                            dx = maxX - minX
                            if hit[1] > modelY / 2.0:
                                maxY = hit[1]
                                minY = modelY - maxY
                            else:
                                minY = hit[1]
                                maxY = modelY - minY
                            dy = maxY - minY
                            if dx > epsilon:
                                while x > maxX:
                                    x -= dx
                                while x < minX:
                                    x += dx
                            if dy > epsilon:
                                while y > maxY:
                                    y -= dy
                                while y < minY:
                                    y += dy
                # TODO impl ellipse bounce

        polyPoints.append([x, y])
        angle += increment
        if angle > twoPi:
            angle -= twoPi
        # if angle returns to start, stop generating before reaching maxPoints.
        if angle < epsilon or twoPi - angle < epsilon:
            print(
                f"Angle returned close enough to start: {angle}, "
                "stopping point generation after one more."
            )
            # do one last point generation to get that closing line done.
            count = maxPoints - 1
    return polyPoints


# Generate the model from the given sequence of points
def genModel(cfg: PolyConfig, polyPoints: list[tuple[float, float]]) -> bd.Part:
    match cfg.boundsMode:
        case RectangleBounds(width, height):
            modelX, modelY = width, height

        case EllipseBounds(majorAxis, minorAxis):
            modelX, modelY = majorAxis, minorAxis

    modelZ = cfg.modelHeight
    frameThickness = cfg.frameThickness
    polyLineThicknessXY = cfg.lineThickness

    with bd.BuildPart() as builder:
        polyPlane = bd.Plane.XY

        # The web
        with bd.BuildSketch(polyPlane) as polySk:
            # Unlike "simple" hplot drawing 2d lines between points, here we need to
            # make extrudable rectangles.
            r = polyLineThicknessXY / 2
            faces = []
            for p1, p2 in zip(polyPoints, polyPoints[1:], strict=False):
                v1, v2 = bd.Vector(p1), bd.Vector(p2)
                diff = v2 - v1
                if diff.length < 1e-6:
                    continue

                unit = diff.normalized()
                perp = bd.Vector(-unit.Y, unit.X) * r

                with bd.BuildLine(mode=bd.Mode.PRIVATE) as seg_line:
                    bd.Line(v1 + perp, v2 + perp)
                    bd.ThreePointArc(v2 + perp, v2 + unit * r, v2 - perp)
                    bd.Line(v2 - perp, v1 - perp)
                    bd.ThreePointArc(v1 - perp, v1 - unit * r, v1 + perp)

                faces.append(bd.make_face(seg_line.edges(), mode=bd.Mode.PRIVATE))

            # Single batch boolean union instead of N incremental unions
            if faces:
                bd.add(faces)
                if cfg.boundaryBehavior != "none":
                    # clip at boundary
                    # TODO: handle ellipse, etc
                    with bd.Locations((modelX / 2, modelY / 2)):
                        bd.Rectangle(modelX, modelY, mode=bd.Mode.INTERSECT)
        bd.extrude(polySk.sketch, amount=modelZ)

        # The frame
        # TODO: handle ellipse, etc
        if cfg.includeFrame:
            with (
                bd.BuildSketch(polyPlane) as frameSk,
                bd.Locations((modelX / 2, modelY / 2)),
            ):
                bd.Rectangle(modelX, modelY)
                bd.Rectangle(
                    modelX - 2 * frameThickness,
                    modelY - 2 * frameThickness,
                    mode=bd.Mode.SUBTRACT,
                )
            bd.extrude(frameSk.sketch, amount=modelZ)
    assert builder.part is not None
    return builder.part


yaml = YAML()
config_path = Path("polyconfig.yaml")
cfg, raw_map = load_or_create_config(config_path)

polyPoints = genPoints2D(cfg)
print(f"{len(polyPoints)} points generated")
# for debugging:
for p in polyPoints:
    print(f"    {p}")

part = genModel(cfg, polyPoints)

show(part)  # For rapid debugging for now...

if __name__ == "__main__":
    filebase = f"{cfg.name}"
    print(f"attempting export of {filebase}")
    # bd.export_step(part, f"renders/{filebase}.step")
    bd.export_stl(part, f"renders/{filebase}.stl")
    print("export complete")
