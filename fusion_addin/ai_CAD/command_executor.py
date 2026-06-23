import adsk.core
import adsk.fusion


def mm_to_cm(value):
    return float(value) / 10.0


def point_3d(x, y, z=0):
    return adsk.core.Point3D.create(mm_to_cm(x), mm_to_cm(y), mm_to_cm(z))


def value_mm(value):
    return adsk.core.ValueInput.createByString(f"{float(value)} mm")


class FusionActionExecutor:
    def __init__(self, app):
        self.app = app
        self.design = adsk.fusion.Design.cast(app.activeProduct)
        if not self.design:
            raise RuntimeError("Open or create a Fusion design before running ai_CAD actions.")

        self.root = self.design.rootComponent
        self.current_sketch = None
        self.last_body = None

    def execute(self, actions):
        self.current_sketch = None
        self.last_body = None

        for action in actions:
            command = action["command"]
            handler = getattr(self, f"create_{command}", None)
            if not handler:
                raise ValueError(f"Unknown command: {command}")
            handler(action)

    # ------------------------------------------------------------------
    # Sketching
    # ------------------------------------------------------------------

    def create_sketch(self, action):
        plane_name = action.get("plane", "xy").lower()
        planes = {
            "xy": self.root.xYConstructionPlane,
            "xz": self.root.xZConstructionPlane,
            "yz": self.root.yZConstructionPlane,
        }

        if plane_name not in planes:
            raise ValueError(f"Unsupported sketch plane: {plane_name}")

        base_plane = planes[plane_name]
        offset = action.get("offset", 0)

        if offset:
            # FIX: offset was previously read from the action dict but never
            # used -- every "offset" sketch landed on the base plane instead
            # of the intended height. This creates a real offset construction
            # plane and sketches on that instead.
            plane_input = self.root.constructionPlanes.createInput()
            plane_input.setByOffset(base_plane, value_mm(offset))
            sketch_plane = self.root.constructionPlanes.add(plane_input)
        else:
            sketch_plane = base_plane

        self.current_sketch = self.root.sketches.add(sketch_plane)

    def create_line(self, action):
        sketch = self.require_sketch()
        sketch.sketchCurves.sketchLines.addByTwoPoints(
            point_3d(action.get("x1", 0), action.get("y1", 0)),
            point_3d(action.get("x2", 0), action.get("y2", 0)),
        )

    def create_circle(self, action):
        sketch = self.require_sketch()
        sketch.sketchCurves.sketchCircles.addByCenterRadius(
            point_3d(action.get("x", 0), action.get("y", 0)),
            mm_to_cm(action["radius"]),
        )

    def create_rectangle(self, action):
        sketch = self.require_sketch()
        x = action.get("x", action.get("x1", 0))
        y = action.get("y", action.get("y1", 0))

        if "width" in action and "height" in action:
            x2 = float(x) + float(action["width"])
            y2 = float(y) + float(action["height"])
        else:
            x2 = action.get("x2", 0)
            y2 = action.get("y2", 0)

        sketch.sketchCurves.sketchLines.addTwoPointRectangle(
            point_3d(x, y),
            point_3d(x2, y2),
        )

    # ------------------------------------------------------------------
    # 3D body-creating operations
    # ------------------------------------------------------------------

    def create_extrude(self, action):
        sketch = self.require_sketch()
        if sketch.profiles.count == 0:
            raise RuntimeError("The current sketch has no closed profile to extrude.")

        operation_name = action.get("operation", "new_body").lower()
        operation = {
            "new_body": adsk.fusion.FeatureOperations.NewBodyFeatureOperation,
            "join": adsk.fusion.FeatureOperations.JoinFeatureOperation,
            "cut": adsk.fusion.FeatureOperations.CutFeatureOperation,
        }.get(operation_name)

        if operation is None:
            raise ValueError(f"Unsupported extrude operation: {operation_name}")

        profile = sketch.profiles.item(0)
        extrudes = self.root.features.extrudeFeatures
        extrude_input = extrudes.createInput(profile, operation)
        extrude_input.setDistanceExtent(False, value_mm(action["distance"]))
        extrude = extrudes.add(extrude_input)

        if extrude.bodies.count:
            self.last_body = extrude.bodies.item(0)

    def create_revolve(self, action):
        """
        NEW. Revolves the active sketch's profile around a construction axis
        to create a solid body -- needed for vases, bottles, bowls, and any
        rotationally symmetric shape.

        Expected action fields:
          - angle: degrees to revolve (default 360)
          - axis: "x" | "y" | "z" (default "z") -- which global axis to
            revolve around. For a profile sketched on the xz-plane with all
            points at x=0 lying on the Z axis, use axis="z".
          - operation: "new_body" | "join" | "cut" (default "new_body")
        """
        sketch = self.require_sketch()
        if sketch.profiles.count == 0:
            raise RuntimeError("The current sketch has no closed profile to revolve.")

        operation_name = action.get("operation", "new_body").lower()
        operation = {
            "new_body": adsk.fusion.FeatureOperations.NewBodyFeatureOperation,
            "join": adsk.fusion.FeatureOperations.JoinFeatureOperation,
            "cut": adsk.fusion.FeatureOperations.CutFeatureOperation,
        }.get(operation_name)

        if operation is None:
            raise ValueError(f"Unsupported revolve operation: {operation_name}")

        axis_name = action.get("axis", "z").lower()
        axes = {
            "x": self.root.xConstructionAxis,
            "y": self.root.yConstructionAxis,
            "z": self.root.zConstructionAxis,
        }
        if axis_name not in axes:
            raise ValueError(f"Unsupported revolve axis: {axis_name}")

        profile = sketch.profiles.item(0)
        revolves = self.root.features.revolveFeatures
        revolve_input = revolves.createInput(profile, axes[axis_name], operation)

        angle_deg = float(action.get("angle", 360))
        angle_value = adsk.core.ValueInput.createByString(f"{angle_deg} deg")
        revolve_input.setAngleExtent(False, angle_value)

        revolve = revolves.add(revolve_input)

        if revolve.bodies.count:
            self.last_body = revolve.bodies.item(0)

    # ------------------------------------------------------------------
    # Operations on an existing body
    # ------------------------------------------------------------------

    def create_shell(self, action):
        """
        NEW. Hollows out the last body, leaving one face open (default: the
        topmost face -- correct for vases/cups). Needed for any hollow
        container shape.

        Expected action fields:
          - thickness: wall thickness in mm
          - open_face: "top" | "bottom" | "none" (default "top")
        """
        body = self.require_body()
        thickness = value_mm(action["thickness"])
        open_face_choice = action.get("open_face", "top").lower()

        face_collection = adsk.core.ObjectCollection.create()

        if open_face_choice in ("top", "bottom"):
            target_face = None
            best_z = None
            for face in body.faces:
                bbox = face.boundingBox
                face_z = (bbox.minPoint.z + bbox.maxPoint.z) / 2.0
                if open_face_choice == "top" and (best_z is None or face_z > best_z):
                    best_z = face_z
                    target_face = face
                elif open_face_choice == "bottom" and (best_z is None or face_z < best_z):
                    best_z = face_z
                    target_face = face
            if target_face is not None:
                face_collection.add(target_face)

        if face_collection.count == 0:
            # Fallback: shell still needs at least one face reference.
            face_collection.add(body.faces.item(0))

        shell_features = self.root.features.shellFeatures
        shell_input = shell_features.createInput(face_collection, False)
        shell_input.insideThickness = thickness
        shell_features.add(shell_input)

    def create_hole(self, action):
        """
        NEW. Composite convenience command matching the schema the model has
        already been trying to use: sketches a circle at (x, y) on the given
        plane/offset, then cuts through the body by `depth`.

        Expected action fields:
          - x, y: center of the hole (mm)
          - diameter: mm
          - depth: mm (how far to cut)
          - plane, offset: same as the sketch command
        """
        plane_name = action.get("plane", "xy")
        offset = action.get("offset", 0)
        self.create_sketch({"plane": plane_name, "offset": offset})

        sketch = self.current_sketch
        radius = float(action["diameter"]) / 2.0
        sketch.sketchCurves.sketchCircles.addByCenterRadius(
            point_3d(action.get("x", 0), action.get("y", 0)),
            mm_to_cm(radius),
        )

        depth = action.get("depth", 1000)
        self.create_extrude({"distance": depth, "operation": "cut"})

    def create_fillet(self, action):
        body = self.require_body()
        radius = value_mm(action["radius"])
        edge_collection = adsk.core.ObjectCollection.create()

        for edge in body.edges:
            edge_collection.add(edge)

        fillet_input = self.root.features.filletFeatures.createInput()
        fillet_input.addConstantRadiusEdgeSet(edge_collection, radius, True)
        self.root.features.filletFeatures.add(fillet_input)

    def create_chamfer(self, action):
        body = self.require_body()
        distance = value_mm(action["distance"])
        edge_collection = adsk.core.ObjectCollection.create()

        for edge in body.edges:
            edge_collection.add(edge)

        chamfer_input = self.root.features.chamferFeatures.createInput(edge_collection, True)
        chamfer_input.setToEqualDistance(distance)
        self.root.features.chamferFeatures.add(chamfer_input)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def require_sketch(self):
        if not self.current_sketch:
            self.create_sketch({"plane": "xy"})
        return self.current_sketch

    def require_body(self):
        if self.last_body:
            return self.last_body

        bodies = self.root.bRepBodies
        if bodies.count == 0:
            raise RuntimeError("No body exists for this operation.")

        self.last_body = bodies.item(bodies.count - 1)
        return self.last_body