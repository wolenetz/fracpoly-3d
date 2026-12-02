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

# TODO impl bounce
BoundaryBehavior = Literal["clip", "modwrap", "bounce-NOTIMPLEMENTED", "none"]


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
    boundsMode: BoundsMode = field(default_factory=EllipseBounds)
    boundaryBehavior: BoundaryBehavior = "clip"
    clipBounds: BoundsMode | None = field(default_factory=RectangleBounds)
    includeFrame: bool = True
    frameThickness: float = 2.0
    lineThickness: float = 0.8
    modelHeight: float = 3.0
    polySides: float = 1.92
    polyRadius: float = 100
    maxPoints: int = 400
    epsilon: float = 1e-9  # tolerance for "returned to start" detection, etc

    @property
    def effectiveClipBounds(self) -> BoundsMode:
        return self.clipBounds if self.clipBounds is not None else self.boundsMode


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
            before="\nOptional override: applicable only for 'clip' boundaryBehavior."
            "\nIf omitted, clips against boundsMode; otherwise clips shape/size",
            after="\n",
        )

        raw_map.yaml_set_comment_before_after_key(
            "maxPoints",
            before="\nExtrusions use time and memory exponentially as this increases",
            after="\n",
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

        polyPoints.append([x, y])
        print(f"increment {increment}, angle {angle}")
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


def fastClipFacesRectangle(
    faces: list[bd.Face], xmin: float, ymin: float, xmax: float, ymax: float
) -> list[bd.Face]:
    keptFaces = []
    boundaryFaces = []
    for f in faces:
        bb = f.bounding_box()
        # 1. Completely outside -> skip immediately (no CAD kernel math needed)
        if xmin >= bb.max.X or xmax <= bb.min.X or ymin >= bb.max.Y or ymax <= bb.min.Y:
            continue
        # 2. Completely inside -> keep as-is without boolean overhead
        if (
            xmin <= bb.min.X
            and xmax >= bb.max.X
            and ymin <= bb.min.Y
            and ymax >= bb.max.Y
        ):
            keptFaces.append(f)
        else:
            # 3. Straddles the boundary -> needs exact boolean clipping
            boundaryFaces.append(f)
    # sequential intersect each boundary-crossing face. Doing them all at once hits
    # bugs in OCCT when faces overlap or touch.
    if boundaryFaces:
        clipRect = bd.Pos((xmin + xmax) / 2, (ymin + ymax) / 2) * bd.Rectangle(
            xmax - xmin, ymax - ymin, mode=bd.Mode.PRIVATE
        )
        for f in boundaryFaces:
            clipped = f & clipRect
            if clipped:
                keptFaces.extend(clipped.faces())
    return keptFaces


def fastClipFacesEllipse(
    faces: list[bd.Face],
    majorAxis: float,
    minorAxis: float,
) -> list[bd.Face]:
    """Filters and batch-clips a list of 2D XY Faces against an axis-aligned ellipse
    spanning [0, majorAxis] x [0, minorAxis].
    """

    def isPointInsideEllipse(x: float, y: float) -> bool:
        u = (2.0 * x / majorAxis) - 1.0
        v = (2.0 * y / minorAxis) - 1.0
        return (u * u + v * v) <= 1.0

    resultFaces: list[bd.Face] = []
    crossingFaces: list[bd.Face] = []
    for f in faces:
        bb = f.bounding_box()
        # 1. Fast Reject: Outside the ellipse's bounding box
        if (
            bb.max.X < 0.0
            or majorAxis < bb.min.X
            or bb.max.Y < 0.0
            or minorAxis < bb.min.Y
        ):
            continue
        # 2. Fast Accept: All 4 bounding box corners are inside the convex ellipse
        if (
            isPointInsideEllipse(bb.min.X, bb.min.Y)
            and isPointInsideEllipse(bb.max.X, bb.min.Y)
            and isPointInsideEllipse(bb.min.X, bb.max.Y)
            and isPointInsideEllipse(bb.max.X, bb.max.Y)
        ):
            resultFaces.append(f)
            continue
        # 3. Collect boundary-crossing faces for a single batched boolean op
        crossingFaces.append(f)
    if crossingFaces:
        rx, ry = majorAxis / 2.0, minorAxis / 2.0
        ellipseMask = bd.Pos(rx, ry) * bd.Ellipse(
            x_radius=rx,
            y_radius=ry,
            mode=bd.Mode.PRIVATE,
        )
        for f in crossingFaces:
            clipped = f & ellipseMask
            if clipped:
                resultFaces.extend(clipped.faces())
    return resultFaces


PointInsideFn = Callable[[float, float], bool]
ClipMaskFn = Callable[[float, float], bd.Face]


def isInsideRect(xDim: float, yDim: float) -> PointInsideFn:
    return lambda x, y: (0.0 <= x <= xDim) and (0.0 <= y <= yDim)


def makeRectMask(xDim: float, yDim: float) -> bd.Face:
    return (
        bd.Rectangle(width=xDim, height=yDim, mode=bd.Mode.PRIVATE)
        .faces()[0]
        .move(bd.Location((xDim / 2.0, yDim / 2.0)))
    )


def isInsideEllipse(xDim: float, yDim: float) -> PointInsideFn:
    def check(x: float, y: float) -> bool:
        u = (2.0 * x / xDim) - 1.0
        v = (2.0 * y / yDim) - 1.0
        return (u * u + v * v) <= 1.0

    return check


def makeEllipseMask(xDim: float, yDim: float, z: float = 0.0) -> bd.Face:
    return (
        bd.Ellipse(x_radius=xDim / 2.0, y_radius=yDim / 2.0, mode=bd.Mode.PRIVATE)
        .faces()[0]
        .move(bd.Location((xDim / 2.0, yDim / 2.0, z)))
    )


def fastClipFaces(
    faces: list[bd.Face],
    xDim: float,
    yDim: float,
    isPointInside: PointInsideFn,
    makeClipMask: ClipMaskFn,
) -> list[bd.Face]:
    """Filters and clips a list of 2D XY Faces against any convex region
    bounded by [0, xDim] x [0, yDim].
    """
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
        clipMask = makeClipMask(xDim, yDim)
        for f in crossingFaces:
            clipped = f & clipMask
            if clipped:
                resultFaces.extend(clipped.faces())
    return resultFaces


# Generate the model from the given sequence of points
# For faster preview of just sketches, don't extrude. But extrude for 3d model.
def genModel(  # noqa: PLR0912, PLR0915
    cfg: PolyConfig,
    polyPoints: list[tuple[float, float]],
    showWithoutExtrudeOrPart: bool,
) -> bd.Part | None:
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

            # modwrap, bounce and none behaviors already clip if necessary
            # during point generation.
            if cfg.boundaryBehavior == "clip":
                # We could have a ton of faces. As face count increases, underlying
                # OCP engine gets exponentially slower. So filter out undesired parts
                # early:
                # Don't add the face if boundary behavior clips it out fully.
                # Clip any faces before adding.
                # This should speed up subsequent operations.
                match cfg.boundsMode:
                    case RectangleBounds():
                        faces = fastClipFacesRectangle(faces, 0, 0, modelX, modelY)
                    case EllipseBounds():
                        faces = fastClipFacesEllipse(faces, modelX, modelY)

            # Single batch boolean union instead of N incremental unions
            if faces:
                if showWithoutExtrudeOrPart:
                    show_object(faces)
                else:
                    bd.add(faces)
        if not showWithoutExtrudeOrPart:
            bd.extrude(polySk.sketch, amount=modelZ)

        # The frame
        if cfg.includeFrame:
            with (
                bd.BuildSketch(polyPlane) as frameSk,
                bd.Locations((modelX / 2, modelY / 2)),
            ):
                match cfg.boundsMode:
                    case RectangleBounds():
                        bd.Rectangle(modelX, modelY)
                        bd.Rectangle(
                            modelX - 2 * frameThickness,
                            modelY - 2 * frameThickness,
                            mode=bd.Mode.SUBTRACT,
                        )
                    case EllipseBounds():
                        bd.Ellipse(modelX / 2, modelY / 2)
                        bd.Ellipse(
                            modelX / 2 - frameThickness,
                            modelY / 2 - frameThickness,
                            mode=bd.Mode.SUBTRACT,
                        )
            if showWithoutExtrudeOrPart:
                show_object(frameSk.sketch)
            else:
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
# showWithoutExtrudeOrPart = True  # Use this setting for rapid preview
showWithoutExtrudeOrPart = False  # Use this setting for full model generation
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
