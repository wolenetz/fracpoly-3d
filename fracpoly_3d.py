# create a 3D part with a fractional polygonal web

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, get_args, get_type_hints

import build123d as bd
from ocp_vscode import reset_show, show, show_object  # For rapid debugging for now
from ruamel.yaml import YAML, CommentedMap

import yaml_util

# TODO impl bounce, thruwrap
BoundaryBehavior = Literal[
    "modwrap", "bounce-NOTIMPLEMENTED", "thruwrap-NOTIMPLEMENTED", "none"
]


@dataclass
class RectangleBounds:
    width: float = 150
    height: float = 150 * 3.0 / 4  # nostalgia: apple ][ physical screen aspect ratio
    type: Literal["rectangle"] = "rectangle"

    @property
    def xDim(self) -> float:
        return self.width

    @property
    def yDim(self) -> float:
        return self.height


@dataclass
class EllipseBounds:
    majorAxis: float = 150
    minorAxis: float = 150 * 3.0 / 4  # nostalgia: apple ][ physical screen aspect ratio
    type: Literal["ellipse"] = "ellipse"

    @property
    def xDim(self) -> float:
        return self.majorAxis

    @property
    def yDim(self) -> float:
        return self.minorAxis


BoundsMode = RectangleBounds | EllipseBounds


@dataclass
class PolyConfig:
    name: str = "default"
    previewOnly: bool = False
    polySides: float = 1.925
    polyRadius: float = 80
    maxPoints: int = 200
    boundsMode: BoundsMode = field(default_factory=RectangleBounds)
    boundaryBehavior: BoundaryBehavior = "modwrap"
    clipBounds: BoundsMode | None = None
    includeFrame: bool = True
    frameThickness: float = 2.0
    lineThickness: float = 0.8
    modelHeight: float = 3.0
    epsilon: float = 1e-7

    @property
    def effectiveClipBounds(self) -> BoundsMode:
        return self.clipBounds if self.clipBounds is not None else self.boundsMode

    @classmethod
    def default(cls) -> "PolyConfig":
        """Creates a populated default configuration for initial YAML generation."""
        return cls(
            boundsMode=RectangleBounds(),
            clipBounds=EllipseBounds(),
        )


PointInsideFn = Callable[[float, float], bool]
ClipMaskFn = Callable[[float, float], bd.Face]


@dataclass(frozen=True, slots=True)
class ClipBoundary:
    """Runtime strategy object for 2D XY face clipping and point containment."""

    xDim: float
    yDim: float
    isPointInside: PointInsideFn
    makeClipMask: ClipMaskFn

    @classmethod
    def fromBounds(cls, bounds: BoundsMode) -> "ClipBoundary":
        match bounds:
            case RectangleBounds(width=w, height=h):
                return cls.rect(xDim=w, yDim=h)
            case EllipseBounds(majorAxis=w, minorAxis=h):
                return cls.ellipse(xDim=w, yDim=h)

    @classmethod
    def rect(cls, xDim: float, yDim: float) -> "ClipBoundary":
        def check(x: float, y: float) -> bool:
            return (0.0 <= x <= xDim) and (0.0 <= y <= yDim)

        def mask(w: float, h: float) -> bd.Face:
            return (
                bd.Rectangle(
                    width=w,
                    height=h,
                    mode=bd.Mode.PRIVATE,
                )
                .faces()[0]
                .move(bd.Location((w / 2.0, h / 2.0)))
            )

        return cls(xDim=xDim, yDim=yDim, isPointInside=check, makeClipMask=mask)

    @classmethod
    def ellipse(cls, xDim: float, yDim: float) -> "ClipBoundary":
        def check(x: float, y: float) -> bool:
            u = (2.0 * x / xDim) - 1.0
            v = (2.0 * y / yDim) - 1.0
            return (u * u + v * v) <= 1.0

        def mask(w: float, h: float) -> bd.Face:
            return (
                bd.Ellipse(
                    x_radius=w / 2.0,
                    y_radius=h / 2.0,
                    mode=bd.Mode.PRIVATE,
                )
                .faces()[0]
                .move(bd.Location((w / 2.0, h / 2.0)))
            )

        return cls(xDim=xDim, yDim=yDim, isPointInside=check, makeClipMask=mask)


def fastClipFaces(
    faces: list[bd.Face],
    boundary: ClipBoundary,
) -> list[bd.Face]:
    """Filters and clips a list of 2D XY Faces against a ClipBoundary"""

    xDim = boundary.xDim
    yDim = boundary.yDim
    isPointInside = boundary.isPointInside
    resultFaces: list[bd.Face] = []
    crossingFaces: list[bd.Face] = []
    for f in faces:
        bb = f.bounding_box()
        # 1. Fast Reject: Outside [0, xDim] x [0, yDim]
        if bb.max.X < 0.0 or xDim < bb.min.X or bb.max.Y < 0.0 or yDim < bb.min.Y:
            continue
        # 2. Fast Accept: All 4 bounding-box corners lie inside the convex region
        if (
            isPointInside(bb.min.X, bb.min.Y)
            and isPointInside(bb.max.X, bb.min.Y)
            and isPointInside(bb.min.X, bb.max.Y)
            and isPointInside(bb.max.X, bb.max.Y)
        ):
            resultFaces.append(f)
            continue
        # 3. Collect boundary-crossing faces
        crossingFaces.append(f)

    if crossingFaces:
        clipMask = boundary.makeClipMask(xDim, yDim)
        for f in crossingFaces:
            clipped = f & clipMask
            if clipped:
                resultFaces.extend(clipped.faces())
    return resultFaces


def load_or_create_config(config_path: Path) -> tuple[PolyConfig, CommentedMap]:
    yaml = YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)

    if not config_path.exists():
        # 1. Instantiate default config
        default_cfg = PolyConfig.default()
        raw_map = yaml_util.sync_to_map(default_cfg, CommentedMap())

        # Optional: Add top-level header comments to the generated file
        raw_map.yaml_set_start_comment("Auto-generated default configuration")

        raw_map.yaml_add_eol_comment("skip extrudes and exports", "previewOnly")
        raw_map.yaml_add_eol_comment(
            "Form web from polygon with this many sides", "polySides"
        )
        raw_map.yaml_add_eol_comment("Form web polygon with this radius", "polyRadius")
        raw_map.yaml_set_comment_before_after_key(
            "maxPoints",
            before="\nExtrusions use time and memory exponentially as this increases",
        )
        raw_map.yaml_set_comment_before_after_key(
            "boundsMode",
            before="\nBoundary type ("
            + ", ".join(
                get_args(get_type_hints(cls)["type"])[0] for cls in get_args(BoundsMode)
            )
            + ")",
            after="\n",
        )
        raw_map.yaml_set_comment_before_after_key(
            "boundaryBehavior", before=f"\n{', '.join(get_args(BoundaryBehavior))}"
        )
        raw_map.yaml_set_comment_before_after_key(
            "clipBounds",
            before="\nOptional override: If omitted or null and boundaryBehavior is not"
            "\n'none', clips using boundsMode. If included, clips specific shape/size.",
        )
        raw_map.yaml_set_comment_before_after_key(
            "epsilon",
            before="\nTolerance for 'returned to start' detection, "
            "minimum modwrap, etc",
        )

        # 2. Write to disk
        config_path.parent.mkdir(parents=True, exist_ok=True)
        with config_path.open("w", encoding="utf-8") as f:
            yaml.dump(raw_map, f)

        print(f"Created configuration file with defaults: {config_path.name}")

        return default_cfg, raw_map

    # Load existing file
    with config_path.open("r", encoding="utf-8") as f:
        raw_map = yaml.load(f) or CommentedMap()

    cfg = yaml_util.load_dataclass(PolyConfig, raw_map)
    print(f"Loaded {cfg.name} from {config_path.name}")
    return cfg, raw_map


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


def modwrap(
    p: tuple[float, float], bounds: tuple[float, float, float, float], epsilon: float
) -> tuple[float, float]:
    x, y = p
    minx, miny, maxx, maxy = bounds
    dx = maxx - minx
    dy = maxy - miny
    # A bit silly, but this approximates my applesoft logic... :)
    if dx > epsilon:
        while x > maxx:
            x -= dx
        while x < minx:
            x += dx
    else:
        x = min(max(minx, x), maxx)
    if dy > epsilon:
        while y > maxy:
            y -= dy
        while y < miny:
            y += dy
    else:
        y = min(max(miny, y), maxy)
    return x, y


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
    oneLast = False

    while count < maxPoints:
        count += 1
        x = (modelX / 2.0) + polyRadius * math.cos(angle)
        y = (modelY / 2.0) + polyRadius * math.sin(angle)
        match cfg.boundsMode:
            case RectangleBounds():
                if boundaryBehavior == "modwrap":
                    x, y = modwrap((x, y), (0, 0, modelX, modelY), epsilon)
                # TODO impl rectangular bounce
                # TODO impl rectangular thruwrap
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
                            if hit[0] > modelX / 2.0:
                                maxX = hit[0]
                                minX = modelX - maxX
                            else:
                                minX = hit[0]
                                maxX = modelX - minX
                            if hit[1] > modelY / 2.0:
                                maxY = hit[1]
                                minY = modelY - maxY
                            else:
                                minY = hit[1]
                                maxY = modelY - minY
                            x, y = modwrap((x, y), (minX, minY, maxX, maxY), epsilon)
                # TODO impl ellipse bounce
                # TODO impl ellipse thruwrap

        polyPoints.append([x, y])
        angle += increment
        if angle > twoPi:
            angle = math.fmod(angle, twoPi)
        # if angle returns to start, stop generating before reaching maxPoints.
        if oneLast:
            break
        if angle < epsilon or twoPi - angle < epsilon:
            print(
                f"Angle returned close enough to start: {angle}, "
                "stopping point generation after one more."
            )
            # do one last point generation to get that closing line done.
            oneLast = True
    return polyPoints


# Generate the model from the given sequence of points
# For faster preview of just sketches, don't extrude. But extrude for 3d model.
def genModel(  # noqa: PLR0912, PLR0915
    cfg: PolyConfig,
    polyPoints: list[tuple[float, float]],
    showWithoutExtrudeOrPart: bool,
) -> bd.Part | None:
    modelZ = cfg.modelHeight
    polyLineThicknessXY = cfg.lineThickness

    with bd.BuildPart() as builder:
        polyPlane = bd.Plane.XY
        clipBoundary = ClipBoundary.fromBounds(cfg.effectiveClipBounds)

        # The web
        print("Sketching web")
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

            if cfg.boundaryBehavior != "none" or cfg.clipBounds is not None:
                # We could have a ton of faces. As face count increases, underlying
                # OCP engine gets exponentially slower. So filter out undesired parts
                # early:
                # Don't add the face if boundary behavior clips it out fully.
                # Clip any faces before adding.
                # This should speed up subsequent operations.
                faces = fastClipFaces(faces, clipBoundary)

            # Single batch boolean union instead of N incremental unions
            if faces:
                if showWithoutExtrudeOrPart:
                    show_object(faces)
                else:
                    print("Adding web to builder")
                    bd.add(faces)
        if not showWithoutExtrudeOrPart:
            print("Extruding web")
            bd.extrude(polySk.sketch, amount=modelZ)

        # The frame
        if cfg.includeFrame:
            with (
                bd.BuildSketch(polyPlane) as frameSk,
            ):
                outerMask = clipBoundary.makeClipMask(
                    clipBoundary.xDim + 2 * cfg.frameThickness,
                    clipBoundary.yDim + 2 * cfg.frameThickness,
                ).move(bd.Location((-cfg.frameThickness, -cfg.frameThickness)))
                innerMask = clipBoundary.makeClipMask(
                    clipBoundary.xDim, clipBoundary.yDim
                )
                frameFace = (outerMask - innerMask).faces()[0]
                if showWithoutExtrudeOrPart:
                    show_object(frameFace)
                else:
                    print("Adding frame to builder")
                    bd.add(frameFace)
            if not showWithoutExtrudeOrPart:
                print("Extruding frame")
                bd.extrude(frameSk.sketch, amount=modelZ)

        if showWithoutExtrudeOrPart:
            return None
        else:
            return builder.part


yaml = YAML()
config_path = Path("polyconfig.yaml")
cfg, raw_map = load_or_create_config(config_path)

polyPoints = genPoints2D(cfg)
print(f"{len(polyPoints)} points generated")
showWithoutExtrudeOrPart = cfg.previewOnly
if showWithoutExtrudeOrPart:
    reset_show()
part = genModel(cfg, polyPoints, showWithoutExtrudeOrPart)

if __name__ == "__main__" and not showWithoutExtrudeOrPart:
    assert part is not None, "No part generated?!"
    show(part)
    filebase = f"{cfg.name}"
    print(f"attempting export of {filebase}")
    # bd.export_step(part, f"renders/{filebase}.step")
    bd.export_stl(part, f"renders/{filebase}.stl")
    print("export complete")

print("Done")
