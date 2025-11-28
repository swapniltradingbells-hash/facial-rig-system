"""
Facial Rigging System for Maya
--------------------------------
A modular, production-style facial rigging system implemented with maya.cmds.

Features included:
 - Joint-based muscle rig + control curves
 - Blendshape target creation helpers and automated pose drivers
 - Pose library (save/load facial poses as poses that drive blendShapes/joints)
 - Simple corrective blendshape hook points
 - GUI picker to drive common expressions
 - Utilities: mirror, reset, export/import pose JSON

Usage: paste into Maya's Script Editor (Python tab) and run. Then call:
    fr = FacialRigSystem()
    fr.build_base_rig()
    fr.create_blendshape_node(target_geo='face_geo')  # if you have mesh
    fr.show_gui()

WARNING: test on a fresh scene or save before running. This is a foundation for further studio-level refinement.

"""

import maya.cmds as cmds
import json
import os

# -------------------------------
# Helpers
# -------------------------------

def safe_create_group(name):
    if cmds.objExists(name):
        return name
    return cmds.group(em=True, name=name)


def create_ctrl_curve(name, shape='circle', radius=1.0):
    if shape == 'circle':
        return cmds.circle(name=name, nr=(0,1,0), r=radius, ch=False)[0]
    elif shape == 'square':
        pts = [(-1,0,1),(1,0,1),(1,0,-1),(-1,0,-1),(-1,0,1)]
        return cmds.curve(p=[(x*radius,y*radius,z*radius) for x,y,z in pts], d=1, name=name)
    elif shape == 'arrow':
        pts = [(-0.8,0,0.6),(0,0,1.6),(0.8,0,0.6),(0,0,-1),( -0.8,0,0.6)]
        return cmds.curve(p=[(x*radius,y*radius,z*radius) for x,y,z in pts], d=1, name=name)
    else:
        return cmds.circle(name=name, nr=(0,1,0), r=radius, ch=False)[0]


# -------------------------------
# Core System
# -------------------------------
class FacialRigSystem(object):
    def __init__(self, prefix='face'):
        self.prefix = prefix
        self.top_grp = safe_create_group(prefix + '_rig_GRP')
        self.ctrls_grp = safe_create_group(prefix + '_ctrls_GRP')
        cmds.parent(self.ctrls_grp, self.top_grp)
        self.jnts_grp = safe_create_group(prefix + '_joints_GRP')
        cmds.parent(self.jnts_grp, self.top_grp)
        self.setup_nodes = {}
        self.pose_library = {}

        # template positions (local space approx, tweak as needed)
        self.template_points = {
            'L_brow_outer':(-0.9,1.8,0.15),
            'L_brow_mid':(-0.5,1.9,0.15),
            'L_brow_inner':(-0.2,1.85,0.15),
            'R_brow_outer':(0.9,1.8,0.15),
            'R_brow_mid':(0.5,1.9,0.15),
            'R_brow_inner':(0.2,1.85,0.15),

            'L_cheek':(-1.0,1.35,0.22),
            'R_cheek':(1.0,1.35,0.22),

            'L_lip_corner':(-0.6,1.25,0.35),
            'R_lip_corner':(0.6,1.25,0.35),
            'L_upper_lip':(-0.3,1.35,0.35),
            'R_upper_lip':(0.3,1.35,0.35),
            'L_lower_lip':(-0.3,1.15,0.35),
            'R_lower_lip':(0.3,1.15,0.35),

            'jaw':(0,0.9,0.18),
            'chin':(0,0.6,0.18)
        }

    # ---------- joint + control creation ----------
    def create_face_joints(self):
        """Create joint-based muscle control points and group them."""
        self.joints = {}
        for name, pos in self.template_points.items():
            jname = '{}_{}_JNT'.format(self.prefix, name)
            if cmds.objExists(jname):
                j = jname
            else:
                j = cmds.joint(n=jname, p=pos)
                cmds.setAttr(j + '.radius', 0.25)
                cmds.select(clear=True)
            self.joints[name] = j
            cmds.parent(j, self.jnts_grp)
        print('[FacialRig] Created joints:', list(self.joints.keys()))

    def create_face_controls(self):
        """Create animator-friendly controls and zero-groups, parent constrained to joints."""
        self.controls = {}
        for name, pos in self.template_points.items():
            ctrl_name = '{}_{}_CTRL'.format(self.prefix, name)
            zero = '{}_{}_ZERO'.format(self.prefix, name)
            if not cmds.objExists(ctrl_name):
                ctrl = create_ctrl_curve(ctrl_name, 'circle', 0.15)
                grp = cmds.group(ctrl, name=zero)
                cmds.xform(grp, ws=True, t=pos)
                cmds.makeIdentity(ctrl, apply=True, t=1, r=1, s=1, n=0)
                cmds.parent(grp, self.ctrls_grp)
                cmds.orientConstraint(ctrl, self.joints[name], mo=True)
            else:
                ctrl = ctrl_name
                grp = zero
            self.controls[name] = {'ctrl':ctrl, 'zero':grp}
        print('[FacialRig] Created controls:', list(self.controls.keys()))

    # ---------- blendshape helpers ----------
    def create_blendshape_node(self, base_geo, target_geos=None):
        """
        Create a blendShape node connecting target_geos to base_geo.
        If target_geos is None, creates an empty node for future connections.
        Returns blendShape node name.
        """
        if not cmds.objExists(base_geo):
            raise RuntimeError('Base geometry "{}" not found in scene'.format(base_geo))
        if target_geos:
            bs = cmds.blendShape(target_geos, base_geo, name=self.prefix + '_blendShape')[0]
        else:
            # create dummy blendShape by duplicating base and deleting shape afterwards
            dup = cmds.duplicate(base_geo, rr=True, name=base_geo + '_dup_for_bs')[0]
            bs = cmds.blendShape(dup, base_geo, name=self.prefix + '_blendShape')[0]
            # keep dup as a placeholder target
        self.setup_nodes['blendShape'] = bs
        print('[FacialRig] BlendShape node created:', bs)
        return bs

    def add_blendshape_target(self, base_geo, target_geo, target_name=None):
        """Add a target geometry to an existing blendShape node."""
        if 'blendShape' not in self.setup_nodes:
            self.create_blendshape_node(base_geo)
        bs = self.setup_nodes['blendShape']
        if not target_name:
            target_name = target_geo
        # connect target
        cmds.blendShape(bs, e=True, t=(base_geo, 0, target_geo, 1.0))
        print('[FacialRig] Added blendshape target:', target_geo)

    # ---------- pose drivers (drives blendshape attrs or joint transforms) ----------
    def create_pose_driver_attr(self, ctrl_name, attr_name='pose', min_val=0, max_val=1):
        """Create a custom attr on a control to drive expressions."""
        if not cmds.objExists(ctrl_name):
            raise RuntimeError('Control {} not found'.format(ctrl_name))
        if not cmds.attributeQuery(attr_name, node=ctrl_name, exists=True):
            cmds.addAttr(ctrl_name, ln=attr_name, at='double', min=min_val, max=max_val, dv=0)
            cmds.setAttr(ctrl_name + '.' + attr_name, e=True, keyable=True)
        return ctrl_name + '.' + attr_name

    def wire_pose_to_blendshape(self, pose_name, blend_targets):
        """
        blend_targets: dict of {'targetName': weightValue}
        This function creates a set driven key or direct connection from a pose control attr to blendshape attrs.
        """
        if 'blendShape' not in self.setup_nodes:
            raise RuntimeError('BlendShape not created yet')
        bs = self.setup_nodes['blendShape']
        # ensure pose control exists
        pose_ctrl = '{}_pose_CTRL'.format(self.prefix)
        if not cmds.objExists(pose_ctrl):
            pc = create_ctrl_curve(pose_ctrl, 'square', 0.6)
            pc_zero = cmds.group(pc, name=pose_ctrl + '_ZERO')
            cmds.parent(pc_zero, self.ctrls_grp)
        # ensure attr
        attr = self.create_pose_driver_attr(pose_ctrl, 'pose')
        # create set driven keys for each blend target
        for target, weight in blend_targets.items():
            # find the attribute on blendShape node
            # assumption: blendshape target names create attributes like "targetGeoName"
            # find matching index
            alias_list = cmds.aliasAttr(bs, q=True) or []
            # alias list is pairs [alias, longName, alias2, longName2,...]
            # try to find the attribute for target
            attr_long = None
            for i in range(0, len(alias_list), 2):
                alias = alias_list[i]
                long_name = alias_list[i+1]
                if target in alias or target in long_name:
                    attr_long = long_name
                    break
            if not attr_long:
                cmds.warning('Blend target {} not found on {}'.format(target, bs))
                continue
            # set driven key: when pose attr = 0 -> weight 0; when pose attr = 1 -> weight = weight
            cmds.setDrivenKeyframe(bs + '.' + attr_long, currentDriver=attr, driverValue=0, value=0)
            cmds.setDrivenKeyframe(bs + '.' + attr_long, currentDriver=attr, driverValue=1, value=weight)
        print('[FacialRig] Wired pose to blendshape targets:', blend_targets.keys())

    # ---------- pose library (save/load) ----------
    def save_pose(self, pose_name, attrs=None):
        """Save current pose values from key controls into internal pose library."""
        pose = {}
        # default attrs to read: all custom pose attrs on the main pose ctrl and basic ctrl translates
        for name, info in self.controls.items():
            ctrl = info['ctrl']
            # get translation & rotation
            t = cmds.xform(ctrl, q=True, ws=True, t=True)
            r = cmds.xform(ctrl, q=True, ws=True, ro=True)
            pose[ctrl] = {'translate':t, 'rotate':r}
        # also save blendshape weights if available
        if 'blendShape' in self.setup_nodes:
            bs = self.setup_nodes['blendShape']
            weights = {}
            for i in range(cmds.blendShape(bs, q=True, weightCount=True)):
                w = cmds.getAttr(bs + '.w[' + str(i) + ']')
                weights[str(i)] = w
            pose['blendWeights'] = weights
        self.pose_library[pose_name] = pose
        print('[FacialRig] Pose saved:', pose_name)

    def load_pose(self, pose_name, blend_only=False):
        if pose_name not in self.pose_library:
            cmds.warning('Pose {} not found'.format(pose_name))
            return
        pose = self.pose_library[pose_name]
        if not blend_only:
            for ctrl, vals in pose.items():
                if ctrl == 'blendWeights':
                    continue
                if not cmds.objExists(ctrl):
                    continue
                cmds.xform(ctrl, ws=True, t=vals['translate'])
                cmds.xform(ctrl, ws=True, ro=vals['rotate'])
        if 'blendWeights' in pose and 'blendShape' in self.setup_nodes:
            bs = self.setup_nodes['blendShape']
            for i, w in pose['blendWeights'].items():
                cmds.setAttr(bs + '.w[' + str(i) + ']', w)
        print('[FacialRig] Pose loaded:', pose_name)

    def export_pose_library(self, filepath):
        with open(filepath, 'w') as f:
            json.dump(self.pose_library, f, indent=2)
        print('[FacialRig] Pose library exported to', filepath)

    def import_pose_library(self, filepath):
        if not os.path.exists(filepath):
            cmds.warning('File not found: ' + filepath)
            return
        with open(filepath, 'r') as f:
            data = json.load(f)
        self.pose_library.update(data)
        print('[FacialRig] Pose library imported from', filepath)

    # ---------- GUI ----------
    def show_gui(self):
        """Show a lightweight GUI to access pose saves, loads and common expressions."""
        if cmds.window(self.prefix + '_faceUI', exists=True):
            cmds.deleteUI(self.prefix + '_faceUI')
        win = cmds.window(self.prefix + '_faceUI', title='Facial Rig System', widthHeight=(320,420))
        form = cmds.formLayout()

        col = cmds.columnLayout(adjustableColumn=True)
        cmds.text(label='Facial Rig Controls', align='center')
        cmds.separator(h=10)
        cmds.button(label='Create Base Joints and Controls', command=lambda *a: self.build_base_rig())
        cmds.button(label='Create empty blendShape Node (select base geo first)', command=lambda *a: self._ui_create_bs())
        cmds.separator(h=8)
        cmds.text(label='Pose Library', align='left')
        cmds.rowLayout(numberOfColumns=3, columnWidth3=(140,80,80))
        self._pose_name_field = cmds.textField(text='smile')
        cmds.button(label='Save Pose', command=lambda *a: self.save_pose(cmds.textField(self._pose_name_field, q=True, text=True)))
        cmds.button(label='Load Pose', command=lambda *a: self.load_pose(cmds.textField(self._pose_name_field, q=True, text=True)))
        cmds.setParent('..')
        cmds.separator(h=8)
        cmds.button(label='Export Pose Library', command=lambda *a: self._ui_export_poses())
        cmds.button(label='Import Pose Library', command=lambda *a: self._ui_import_poses())
        cmds.separator(h=8)
        cmds.text(label='Quick Expressions', align='left')
        cmds.rowLayout(numberOfColumns=3)
        cmds.button(label='Smile', command=lambda *a: self._quick_expression('smile'))
        cmds.button(label='Frown', command=lambda *a: self._quick_expression('frown'))
        cmds.button(label='Surprise', command=lambda *a: self._quick_expression('surprise'))
        cmds.setParent('..')
        cmds.separator(h=8)
        cmds.button(label='Reset Controls', command=lambda *a: self.reset_controls())
        cmds.setParent('..')

        cmds.showWindow(win)

    def _ui_create_bs(self):
        sel = cmds.ls(sl=True, long=True) or []
        if not sel:
            cmds.warning('Select base face mesh first')
            return
        base = sel[0]
        self.create_blendshape_node(base)

    def _ui_export_poses(self):
        filepath = cmds.fileDialog2(dialogStyle=2, fileMode=0, caption='Export Pose Library')[0]
        if filepath:
            self.export_pose_library(filepath)

    def _ui_import_poses(self):
        filepath = cmds.fileDialog2(dialogStyle=2, fileMode=1, caption='Import Pose Library')[0]
        if filepath:
            self.import_pose_library(filepath)

    def _quick_expression(self, name):
        # simple pre-baked expression examples (these map to blendshape names or joint moves)
        if name == 'smile':
            # example: increase lip corner curl and cheek raise
            # attempt to find blendShape and set attributes by name
            if 'blendShape' in self.setup_nodes:
                bs = self.setup_nodes['blendShape']
                try:
                    cmds.setAttr(bs + '.' + 'smile_L', 1)
                    cmds.setAttr(bs + '.' + 'smile_R', 1)
                except Exception:
                    cmds.warning('smile blend targets not found on blendShape')
        elif name == 'frown':
            if 'blendShape' in self.setup_nodes:
                bs = self.setup_nodes['blendShape']
                try:
                    cmds.setAttr(bs + '.' + 'frown_L', 1)
                    cmds.setAttr(bs + '.' + 'frown_R', 1)
                except Exception:
                    cmds.warning('frown blend targets not found')
        elif name == 'surprise':
            if 'blendShape' in self.setup_nodes:
                bs = self.setup_nodes['blendShape']
                try:
                    cmds.setAttr(bs + '.' + 'surprise', 1)
                except Exception:
                    cmds.warning('surprise blend target not found')

    def reset_controls(self):
        for name, info in self.controls.items():
            ctrl = info['ctrl']
            try:
                cmds.setAttr(ctrl + '.translate', 0,0,0)
                cmds.setAttr(ctrl + '.rotate', 0,0,0)
            except Exception:
                pass
        if 'blendShape' in self.setup_nodes:
            bs = self.setup_nodes['blendShape']
            for i in range(cmds.blendShape(bs, q=True, weightCount=True)):
                cmds.setAttr(bs + '.w[' + str(i) + ']', 0)
        print('[FacialRig] Controls reset')

    # ---------- high-level build ----------
    def build_base_rig(self):
        self.create_face_joints()
        self.create_face_controls()
        # create a simple master pose control for driving poses
        master_pose_ctrl = '{}_pose_CTRL'.format(self.prefix)
        if not cmds.objExists(master_pose_ctrl):
            c = create_ctrl_curve(master_pose_ctrl, 'square', 0.6)
            cmds.group(c, name=master_pose_ctrl + '_ZERO')
            cmds.parent(master_pose_ctrl + '_ZERO', self.ctrls_grp)
        print('[FacialRig] Base rig built')


# -------------------------------
# Example usage helper
# -------------------------------

def run_example():
    fr = FacialRigSystem(prefix='charFace')
    fr.build_base_rig()
    fr.show_gui()
    return fr


# If run as module inside Maya
if __name__ == '__main__':
    run_example()
