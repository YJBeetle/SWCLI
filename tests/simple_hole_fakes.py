"""Synthetic native objects for H8 tests; never Windows acceptance evidence."""
from contextlib import ExitStack
import math
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from swcli.simple_hole import expected_metrics
from swcli.hosts import windows_simple_holes as native
from swcli.hosts.windows_entity_observation import FaceBinding
from swcli.hosts.windows_simple_hole_geometry import box_lines

PARAMS = dict(entity_id="e-123abc", diameter_mm=6., center_mm=[7., -4., 0.], end_condition="through-all")
CTX = dict(document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd34ef56")


def line(a, b):
    length = math.dist(a, b)
    curve = NS(IsLine=True, IsCircle=False, LineParams=[*(v / 1000 for v in a), *((y-x)/length for x, y in zip(a,b))])
    params = NS(CurveType=3001, Sense=True, StartPoint=[v/1000 for v in a], EndPoint=[v/1000 for v in b], UMinValue=0., UMaxValue=length/1000)
    return NS(GetCurve=curve, GetCurveParams3=params)


def circle(z):
    curve = NS(IsLine=False, IsCircle=True, CircleParams=[.007,-.004,z/1000,0,0,1,.003])
    params = NS(CurveType=3002, Sense=True, StartPoint=[.010,-.004,z/1000], EndPoint=[.010,-.004,z/1000], UMinValue=0., UMaxValue=2*math.pi)
    return NS(GetCurve=curve, GetCurveParams3=params)


class Fixture:
    def __init__(self, hole=False, thickness=10):
        self.hole, self.thickness = hole, thickness
        self.definition = NS(Diameter=.006, Type=1, ReverseDirection=False, DraftWhileExtruding=False,
                             DraftAngle=0., FeatureScope=True, AutoSelect=True)
        self.feature = NS(GetTypeName2="SketchHole", GetDefinition=self.definition)
        self.boss = NS(GetTypeName2="Extrusion")
        self.count, self.clear_count, self.select_count = 0, 0, 0
        self.selection = NS(GetSelectedObjectCount2=lambda mark:self.count, CreateSelectData=lambda:NS(),
                            GetSelectedObjectType3=lambda *a:2, GetSelectedObjectMark=lambda *a:0,
                            GetSelectedObject6=lambda *a:self.selected_face, GetSelectionPoint2=lambda *a:self.point)
        self.document = NS(GetType=1, IsOpenedViewOnly=False, IsOpenedReadOnly=False, GetPathName="",
                           GetUpdateStamp=0, GetSaveFlag=True, SelectionManager=self.selection,
                           SketchManager=NS(ActiveSketch=None), GetConfigurationCount=1, GetConfigurationNames=["Default"],
                           ConfigurationManager=NS(ActiveConfiguration=NS(Name="Default")), Extension=NS(NeedsRebuild2=0),
                           ClearSelection2=self.clear, EditRebuild3=True)
        self.app = NS(RevisionNumber="33.5.0", Visible=False, GetDocumentCount=1, ActiveDoc=self.document,
                      IsSame=lambda a,b: int(a is b))
        self.calls = []
        self.closest_raw = (.007, -.004, 0., -.007, -.004)
        self.dispatch_events = []
        self.qi_error = None
        self.document.FeatureManager = NS(SimpleHole2=self.create)
        self.build()
        self.binding = FaceBinding(self.entry, self.body, b"entry")
        self.profile = dict(geometry=dict(kind="rectangle", width_mm=40., height_mm=30., center_mm=dict(x=0., y=0., z=0.)),
                            model_to_sketch_transform=[1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0])

    def clear(self, all):
        self.clear_count += 1
        self.count = 0

    def select(self, append, data):
        self.select_count += 1
        self.count = 1
        self.selected_face, self.point = self.entry, [data.X, data.Y, data.Z]
        return True

    def create(self, *args):
        self.calls.append(args)
        self.hole = True
        self.document.GetUpdateStamp += 1
        self.build()
        return self.feature

    def build(self):
        t, hole = self.thickness, self.hole
        self.body = NS(GetType=0, IsSheetMetal=False)
        self.faces = []
        for axis in range(3):
            for sign in (-1, 1):
                normal = [sign if index == axis else 0 for index in range(3)]
                position = sign * (20 if axis == 0 else 15) if axis < 2 else (0 if sign == -1 else t)
                point = [position/1000 if index == axis else 0 for index in range(3)]
                area = (30 if axis == 0 else 40)*t if axis < 2 else 1200-(9*math.pi if hole else 0)
                face = NS(GetSurface=NS(IsPlane=True, IsCylinder=False, PlaneParams=normal+point),
                          Normal=normal, FaceInSurfaceSense=False, GetArea=area/1e6,
                          GetBody=self.body, GetLoops=[NS(IsOuter=True, GetEdgeCount=4)])
                self.faces.append(face)
                if axis == 2:
                    if sign == -1: self.entry = face
                    else: self.exit = face
        self.entry.GetClosestPointOn = Mock(side_effect=AssertionError("must QI IFace2 before method dispatch"))
        self.entry.Select4 = self.select
        self.edges = [line(a,b) for a,b in box_lines(t)]
        if hole:
            self.wall = NS(GetSurface=NS(IsPlane=False, IsCylinder=True, CylinderParams=[.007,-.004,0.,0.,0.,1.,.003]),
                           FaceInSurfaceSense=True, GetArea=6*math.pi*t/1e6, GetBody=self.body, GetFeature=self.feature)
            self.faces.append(self.wall)
            self.circles = [circle(z) for z in (0,t)]
            for edge, face in zip(self.circles, (self.entry,self.exit)):
                edge.GetTwoAdjacentFaces2 = [face,self.wall]
                face.GetLoops.append(NS(IsOuter=False,GetEdgeCount=1,GetEdges=[edge]))
            seam = line((10,-4,0),(10,-4,t))
            seam.GetTwoAdjacentFaces2 = [self.wall,self.wall]
            self.edges += self.circles + [seam]
        for edge in self.edges: edge.GetBody = self.body
        metrics = expected_metrics(t,hole=hole)
        self.body.GetMassProperties = lambda density:[*(v/1000 for v in metrics["centroid_mm"]),metrics["volume_mm3"]/1e9, metrics["surface_area_mm2"]/1e6,*([0.]*7)]
        self.body.GetFaces, self.body.GetFaceCount = self.faces, len(self.faces)
        self.body.GetEdges, self.body.GetEdgeCount = self.edges, len(self.edges)
        self.document.GetBodies2 = lambda *args:[self.body]
        self.definition.GetFeatureScopeBodiesCount = 1
        self.definition.FeatureScopeBodies = [self.body]

    def patches(self):
        stack = ExitStack()
        owner = self
        raw_face = object()
        def query(iid, dispatch):
            owner.dispatch_events.append(("QI", iid, dispatch))
            if owner.qi_error: raise owner.qi_error
            return raw_face
        class FaceMethodDispatch:
            flagged = False
            def _FlagAsMethod(self, name):
                owner.dispatch_events.append(("method",name))
                assert name == "GetClosestPointOn"
                self.flagged = True
            def GetClosestPointOn(self, *point):
                assert self.flagged, "late-bound method must not become PROPERTYGET"
                owner.dispatch_events.append(("closest",point))
                return owner.closest_raw
        def dynamic(value):
            if value is raw_face: return FaceMethodDispatch()
            assert value is owner.entry
            return NS(_oleobj_=NS(QueryInterface=query))
        stack.enter_context(patch.dict("sys.modules", {
            "pythoncom":NS(IID_IDispatch="IDispatch"), "pywintypes":NS(IID=lambda value:value),
            "win32com.client.dynamic":NS(DumbDispatch=dynamic)}))
        for name, value in (("sys", NS(platform="win32")), ("is_wine", lambda:False),
                            ("_running_command", lambda app:dict(ui_active=False)),
                            ("_cast_definition", lambda data:data),
                            ("_list_features", lambda app,doc:[self.boss]+([self.feature] if self.hole else [])),
                            ("_profile", lambda *args:self.profile),
                            ("_diagnose_features", lambda *args:dict(healthy=True,truncated=False))):
            stack.enter_context(patch.object(native,name,value))
        return stack

    def create_hole(self, check=None, params=None):
        return native.create_simple_hole(app=self.app, document=self.document, binding=self.binding,
            values=PARAMS if params is None else params, expected_stamp=0, check_target=check or (lambda stamp:None))

    def inspect(self):
        return native.inspect_simple_hole(app=self.app,document=self.document)

    def public(self, result):
        return dict(result, feature_id="f-123abc", session_id="agent", document=dict(document_id=CTX["document_id"],
            type=1, title="Part1", path=self.document.GetPathName, current=True, active=True,
            modified=self.document.GetSaveFlag, update_stamp=self.document.GetUpdateStamp))
