#!/usr/bin/env python3
"""Vehicle collision envelope from the actual SDF geometry (not point statistics)."""
import json
import math
import re
import sys
import xml.etree.ElementTree as ET


def _pose(elem):
    p = elem.find("pose")
    if p is None or not p.text:
        return (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    v = [float(x) for x in p.text.split()]
    while len(v) < 6:
        v.append(0.0)
    return tuple(v[:6])


def parse_sdf(path):
    tree = ET.parse(path)
    root = tree.getroot()
    model = root.find("model") if root.tag == "sdf" else root
    links = []
    for link in model.findall("link"):
        lname = link.get("name")
        lpose = _pose(link)
        cols = []
        for col in link.findall("collision"):
            cpose = _pose(col)
            geom = col.find("geometry")
            if geom is None:
                continue
            box = geom.find("box")
            cyl = geom.find("cylinder")
            if box is not None:
                size = [float(x) for x in box.find("size").text.split()]
                cols.append({"type": "box", "size": size,
                             "origin": [cpose[0], cpose[1], cpose[2]]})
            elif cyl is not None:
                length = float(cyl.find("length").text)
                radius = float(cyl.find("radius").text)
                cols.append({"type": "cylinder", "length": length, "radius": radius,
                             "origin": [cpose[0], cpose[1], cpose[2]]})
        links.append({"name": lname, "pose": list(lpose[:3]), "collisions": cols})
    return links


def envelope(links):
    """Compute the collision envelope: max horizontal radius and vertical half-height."""
    max_r = 0.0
    zmin, zmax = 0.0, 0.0
    contributors = []
    for lk in links:
        lx, ly, lz = lk["pose"]
        for c in lk["collisions"]:
            ox, oy, oz = c["origin"]
            cx, cy, cz = lx + ox, ly + oy, lz + oz
            if c["type"] == "box":
                sx, sy, sz = c["size"]
                # max horizontal distance from body origin to box corner
                r = math.hypot(abs(cx) + sx / 2.0, abs(cy) + sy / 2.0)
                ztop = cz + sz / 2.0
                zbot = cz - sz / 2.0
                desc = "box %.3fx%.3fx%.3f at (%.3f,%.3f,%.3f)" % (sx, sy, sz, cx, cy, cz)
            else:
                r = math.hypot(cx, cy) + c["radius"]
                ztop = cz + c["length"] / 2.0
                zbot = cz - c["length"] / 2.0
                desc = "cyl r=%.3f l=%.3f at (%.3f,%.3f,%.3f)" % (c["radius"], c["length"], cx, cy, cz)
            zmax = max(zmax, ztop)
            zmin = min(zmin, zbot)
            if r > max_r:
                max_r = r
            contributors.append({"link": lk["name"], "collision": desc,
                                 "horizontal_radius": round(r, 4),
                                 "z": [round(zbot, 4), round(ztop, 4)]})
    return {"horizontal_radius": round(max_r, 4),
            "z_min": round(zmin, 4), "z_max": round(zmax, 4),
            "v_height": round(zmax - zmin, 4),
            "contributors": contributors}


def clearance_report(env, motion_radius=0.5, obstacle_clearance=0.35):
    total = env["horizontal_radius"] + motion_radius
    return {
        "physical_radius": env["horizontal_radius"],
        "motion_radius_limit": motion_radius,
        "required_center_distance": round(total, 3),
        "obstacle_clearance_assumed": obstacle_clearance,
        "net_margin": round(total - obstacle_clearance, 3),
        "note": "required_center_distance = physical hull + motion envelope; must not exceed measured free space",
    }


if __name__ == "__main__":
    sdf = sys.argv[1] if len(sys.argv) > 1 else \
        "/opt/uav-inspect-agent/models/iris_3d_lidar/iris_3d_lidar_only.sdf"
    out = sys.argv[2] if len(sys.argv) > 2 else \
        "/opt/uav-inspect-agent/outputs/vehicle_envelope.json"
    links = parse_sdf(sdf)
    env = envelope(links)
    rep = {"sdf": sdf, "links": len(links), "envelope": env,
           "clearance": clearance_report(env)}
    json.dump(rep, open(out, "w"), indent=1)
    print(json.dumps({"horizontal_radius": env["horizontal_radius"],
                      "z": [env["z_min"], env["z_max"]],
                      "clearance": rep["clearance"]}, indent=1))
