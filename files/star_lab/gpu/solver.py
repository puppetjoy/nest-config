"""Data-only sheet protocol and independent CPU verification. SI units."""
import json
import math
import resource

REVISIONS = ('sheet1', 'sheet2')


def cpu():
    return sum(u.ru_utime + u.ru_stime for u in map(resource.getrusage, (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)))


def require(condition):
    if not condition:
        raise ValueError('invalid synthetic sheet')


def unique(items):
    require(len(dict(items)) == len(items))
    return dict(items)


def vector(v, n=3):
    require(type(v) is list and len(v) == n and all(type(x) in (int, float) and abs(x) <= 10 for x in v))
    return v


def sub(a, b):
    return [x-y for x, y in zip(a, b)]


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def decode(raw, revision):
    require(revision in REVISIONS and len(raw) <= 1048576)
    data = json.loads(raw.decode('utf8'), object_pairs_hook=unique)
    require(type(data) is dict and data.keys() == {'synthetic', 'vertices', 'elements'} and data['synthetic'] is True)
    verts, faces = data['vertices'], data['elements']
    require(type(verts) is list and 3 <= len(verts) <= 8192 and type(faces) is list and 1 <= len(faces) <= 4096)
    for v in verts:
        vector(v)
    rows = []
    for item in faces:
        require(type(item) is list and len(item) == 4)
        ids, uv, probe, overlap = item
        require(type(ids) is list and len(ids) == 3 and all(type(i) is int and 0 <= i < len(verts) for i in ids))
        require(type(overlap) in (float, int) and 0 <= overlap <= 1)
        a, b, c = (verts[i] for i in ids)
        e, f = sub(b, a), sub(c, a)
        area2 = dot(e, e)*dot(f, f)
        require(area2 - dot(e, f)**2 > max(1e-18, 1e-7*area2))
        u, v, w, z = vector(uv, 4)  # edge rows, not chart origins
        det = u*z-v*w
        require(abs(det) >= 1e-9)
        grad = [x/det for x in (z, -v, -w, u)]
        require(max(map(abs, grad)) <= 1e5 and max(map(abs, e+f))*max(map(abs, grad)) <= 20)
        scale = -(3e6/(6-6**-2))*.0004*(1+overlap)*abs(det)/2
        rows.extend(a+b+c+vector(probe)+grad+[scale]+ids)
    return len(verts), rows


def closest(a, b, c, p):
    # Compare clamped edge projections and the plane projection when inside.
    e, f, q = sub(b, a), sub(c, a), sub(p, a)
    l, m, h = dot(e, e), dot(e, f), dot(f, f)
    t = (h*dot(q, e)-m*dot(q, f))/(l*h-m*m)
    s = (l*dot(q, f)-m*dot(q, e))/(l*h-m*m)
    if t >= 0 and s >= 0 and t+s <= 1:
        return [x-t*y-s*z for x, y, z in zip(q, e, f)]
    candidates = []
    for start, end in ((a, b), (b, c), (c, a)):
        edge, d = sub(end, start), sub(p, start)
        k = min(1, max(0, dot(d, edge)/dot(edge, edge)))
        candidates.append([x-k*y for x, y in zip(d, edge)])
    return min(candidates, key=lambda x: dot(x, x))


def reference(mesh, revision):
    count, rows = mesh
    force, delta, squared = [0.0]*(3*count), [], []
    for i in range(0, len(rows), 20):
        a, b, c, p = [rows[j:j+3] for j in range(i, i+12, 3)]
        d = closest(a, b, c, p)
        delta.extend(d)
        if revision == 'sheet2':
            squared.append(dot(d, d))
        u, v, w, z, scale, *ids = rows[i+12:i+20]
        grad = [[-u-v, u, v], [-w-z, w, z]]
        f, g = [[dot(k, axis) for axis in zip(a, b, c)] for k in grad]
        l, m, h = dot(f, f), dot(f, g), dot(g, g)
        inv = 1/max(.49, l*h-m*m)**2
        for j, vertex in enumerate(ids):
            for axis, (x, y) in enumerate(zip(f, g)):
                force[3*vertex+axis] += scale*(grad[0][j]*(x-(h*x-m*y)*inv) + grad[1][j]*(y-(l*y-m*x)*inv))
    return delta+squared+force


def verify(mesh, revision, result):
    start = cpu()
    expected = reference(mesh, revision)
    elapsed = cpu()-start
    actual = result['values']
    if (result['solver'] != revision or len(actual) != len(expected) or
            not all(type(x) is float and math.isclose(x, y, abs_tol=1e-9, rel_tol=1e-8) for x, y in zip(actual, expected))):
        raise ValueError('solver parity failure')
    result.update(oracle_cpu_s=elapsed, max_error=max(abs(x-y) for x, y in zip(actual, expected)))
