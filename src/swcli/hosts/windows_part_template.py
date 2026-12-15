"""Exact standard SW 33.5 part template and non-driving table controls."""

_TEMPLATE = (
    "FavoriteFolder", "HistoryFolder", "SelectionSetFolder", "SensorFolder",
    "DocsFolder", "DetailCabinet", "NotesAreaFtrFolder", "AnnotationViewFeat",
    "FtrFolder", "InkMarkupFolder", "EnvFolder", "AmbientLight",
    "DirectionLight", "DirectionLight", "DirectionLight", "DirectionLight",
    "SolidBodyFolder", "SurfaceBodyFolder", "CommentsFolder", "EqnFolder",
    "MaterialFolder", "RefPlane", "RefPlane", "RefPlane", "OriginProfileFeature",
    "ConfigTableFolder", "NativeConfigurationTableFeature",
)


def check_controls(app, document, kinds, *, read, require, identical):
    require(read(read(document, "Extension"), "HasDesignTable") is False,
            "stock has a design table or unknown design table state")
    count = read(read(document, "GetEquationMgr"), "GetCount")
    require(type(count) is int and count == 0,
            "stock equations are not supported")
    folder, table = (kinds[i][0] for i in (len(_TEMPLATE)-2, len(_TEMPLATE)-1))
    child = read(folder, "GetFirstSubFeature")
    require(identical(app, child, table) and identical(app, table, child)
            and read(child, "GetNextSubFeature") is None and read(child, "GetFirstSubFeature") is None,
            "unexpected configuration table contents")
