"""Synthetic native-shaped K20 fixtures; never native acceptance evidence."""
import math
import struct
from types import SimpleNamespace as NS

TRANSFORM = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]
CORNERS = [(-20, -15), (20, -15), (20, 15), (-20, 15)]
HOLES = [(-10, -5, 3), (6, -3, 2), (0, 8, 1)]
APP = NS(IsSame=lambda a, b: int(a is b))


def obj(**kwargs):
    return NS(_oleobj_=True, **kwargs)


def metrics():
    a = 1200 - 14 * math.pi
    return dict(solid_body_count=1, volume_mm3=12000 - 140 * math.pi,
                surface_area_mm2=3800 + 92 * math.pi,
                centroid_mm=dict(x=66 * math.pi / a, y=49 * math.pi / a, z=5))


def line_edge(a, b):
    a, b = [v / 1000 for v in a], [v / 1000 for v in b]
    length = math.dist(a, b)
    direction = [(y - x) / length for x, y in zip(a, b)]
    status = struct.unpack("<d", struct.pack("<ii", 1, 0))[0]
    curve = obj(IsLine=True, IsCircle=False, LineParams=(*a, *direction),
                GetLength3=lambda lo, hi: hi - lo,
                Evaluate2=lambda u, d: [x + u * v for x, v in zip(a, direction)] + [status])
    p = obj(CurveType=3001, Sense=True, StartPoint=a, EndPoint=b, UMinValue=0., UMaxValue=length)
    return obj(GetCurve=curve, GetCurveParams3=p)


def circle_edge(x, y, r, z):
    x, y, r, z = (v / 1000 for v in (x, y, r, z))
    status = struct.unpack("<d", struct.pack("<ii", 1, 0))[0]
    curve = obj(IsLine=False, IsCircle=True, CircleParams=[x, y, z, 0, 0, 1, r],
                GetLength3=lambda lo, hi: (hi - lo) * r,
                Evaluate2=lambda u, d: [x + r * math.cos(u), y + r * math.sin(u), z, status])
    point = [x + r, y, z]
    p = obj(CurveType=3002, Sense=True, StartPoint=point, EndPoint=point.copy(), UMinValue=0., UMaxValue=math.tau)
    return obj(GetCurve=curve, GetCurveParams3=p)


def loops(z=0):
    frame = obj(IsOuter=True, GetEdges=[line_edge((*a, z), (*b, z))
                for a, b in zip(CORNERS, CORNERS[1:] + CORNERS[:1])])
    return [frame] + [obj(IsOuter=False, GetEdges=[circle_edge(x, y, r, z)]) for x, y, r in HOLES]


def sketch():
    s = obj(Is3D=False, ModelToSketchTransform=obj(ArrayData=TRANSFORM.copy()))
    def point(x, y):
        return obj(X=x / 1000, Y=y / 1000, Z=0.)
    lines = [obj(GetType=0, ConstructionGeometry=False, GetSketch=s,
                 GetStartPoint2=point(*a), GetEndPoint2=point(*b))
             for a, b in zip(CORNERS, CORNERS[1:] + CORNERS[:1])]
    circles = [obj(GetType=1, ConstructionGeometry=False, GetSketch=s, IsCircle=1,
                   GetCenterPoint2=point(x, y), GetRadius=r / 1000) for x, y, r in HOLES]
    s.GetSketchSegments = lines + circles
    s.GetSketchContours = [obj(IsClosed=True, GetSketchSegments=group) for group in (lines, *[[c] for c in circles])]
    material = loops()
    for i, loop in enumerate(material):
        loop.GetNext = material[i + 1] if i < 3 else None
    s.GetSketchRegions = [obj(Sketch=s, GetFirstLoop=material[0])]
    for x, y, r in HOLES:
        s.GetSketchRegions.append(obj(Sketch=s, GetFirstLoop=obj(
            IsOuter=True, GetEdges=[circle_edge(x, y, r, 0)], GetNext=None)))
    return s


def solid():
    body = obj(GetType=0)
    rows, handles = [], []
    for normal, position, area in (
        ([0, 0, -1], [0, 0, 0], 1200-14*math.pi), ([0, 0, 1], [0, 0, 10], 1200-14*math.pi),
        ([-1, 0, 0], [-20, 0, 0], 300), ([1, 0, 0], [20, 0, 0], 300),
        ([0, -1, 0], [0, -15, 0], 400), ([0, 1, 0], [0, 15, 0], 400)):
        borders = loops(position[2]) if normal[2] else [obj(IsOuter=True)]
        face = obj(GetLoops=borders, GetLoopCount=len(borders))
        rows.append(dict(surface_kind="plane", area_mm2=area,
                         surface_geometry=dict(plane=dict(outward_normal=normal, point_mm=position))))
        handles.append(NS(face=face, body=body))
    for i, (x, y, r) in enumerate(HOLES):
        rims = [handles[j].face.GetLoops[i + 1].GetEdges[0] for j in (0, 1)]
        seam = line_edge((x+r, y, 0), (x+r, y, 10))
        wall = obj(GetEdges=rims + [seam])
        seam.GetTwoAdjacentFaces2 = [wall, wall]
        for j, rim in enumerate(rims):
            rim.GetTwoAdjacentFaces2 = [handles[j].face, wall]
        rows.append(dict(surface_kind="cylinder", area_mm2=math.tau*r*10,
                         surface_geometry=dict(face_normal_opposes_surface=True,
                            cylinder=dict(axis_point_mm=[x, y, 0], radius_mm=r, axis_direction=[0, 0, -1]))))
        handles.append(NS(face=wall, body=body))
    return NS(app=APP, body=body, document=NS(GetBodies2=lambda kind, visible: [body]),
              rows=rows, handles=handles, metrics=metrics())
