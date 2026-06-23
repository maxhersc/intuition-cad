<file name=fusion_parametric_block.py>import adsk.core, adsk.fusion, traceback

def run(context):
    try:
        app = adsk.core.Application.get()
        design = adsk.fusion.Design.cast(app.activeProduct)
        root = design.rootComponent

        # -------------------------
        # PARAMETERS
        # -------------------------
        width = 40.0
        height = 20.0
        thickness = 10.0
        hole_dia = 5.0
        hole_offset = 10.0

        # -------------------------
        # SKETCH
        # -------------------------
        sketches = root.sketches
        xyPlane = root.xYConstructionPlane
        sketch = sketches.add(xyPlane)

        lines = sketch.sketchCurves.sketchLines

        p1 = adsk.core.Point3D.create(0, 0, 0)
        p2 = adsk.core.Point3D.create(width, height, 0)

        lines.addTwoPointRectangle(p1, p2)

        # -------------------------
        # EXTRUDE
        # -------------------------
        prof = sketch.profiles.item(0)
        extrudes = root.features.extrudeFeatures

        extInput = extrudes.createInput(
            prof,
            adsk.fusion.FeatureOperations.NewBodyFeatureOperation
        )

        distance = adsk.core.ValueInput.createByReal(thickness)
        extInput.setDistanceExtent(False, distance)

        extrudes.add(extInput)

        # -------------------------
        # HOLE SKETCH
        # -------------------------
        holeSketch = root.sketches.add(xyPlane)
        holeSketch.sketchCurves.sketchCircles.addByCenterRadius(
            adsk.core.Point3D.create(hole_offset, hole_offset, 0),
            hole_dia / 2
        )

        holeProf = holeSketch.profiles.item(0)

        cutInput = extrudes.createInput(
            holeProf,
            adsk.fusion.FeatureOperations.CutFeatureOperation
        )

        cutInput.setDistanceExtent(False, distance)
        extrudes.add(cutInput)

    except:
        if app:
            app.userInterface.messageBox('Failed:\n{}'.format(traceback.format_exc()))</file>