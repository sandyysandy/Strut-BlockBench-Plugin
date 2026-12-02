/**
 * A signed distance field of a triangle mesh on a regular grid: how far a point is from the surface (negative inside) and which way is out. A line-for-line port of
 * the game's {@code MeshSdf} and the building half of {@code ModelSdfs}, so the preview's bodies are the shapes the game's bodies are (a bone's own geometry, not a
 * box or capsule around it). No Blockbench globals
 */

/** The finest cell, in blocks: half of a model pixel */
export const MIN_CELL = 1 / 32;
/** How far from the surface a field is meaningful, blocks */
export const BAND = 0.25;
/** The most cells along the longest side of a bone's grid */
export const MAX_DIM = 64;
/** A bone this small on its longest side (model units) is not worth a shape */
export const MIN_EXTENT = 1.0;

const f32 = Math.fround;

export class MeshSdf {
    /** The bounding sphere of the grid, bone-local blocks */
    readonly cx: number;
    readonly cy: number;
    readonly cz: number;
    readonly radius: number;

    constructor(
        readonly ox: number, readonly oy: number, readonly oz: number, readonly cell: number,
        readonly nx: number, readonly ny: number, readonly nz: number, readonly value: Float32Array, readonly band: number,
        /** The triangles the field was made from (nine numbers each, the field's space), for the exact distance a few points ask for */
        private readonly triangles: Float32Array = new Float32Array(0),
    ) {
        const ex = f32((nx - 1) * cell * 0.5);
        const ey = f32((ny - 1) * cell * 0.5);
        const ez = f32((nz - 1) * cell * 0.5);

        this.cx = f32(ox + ex);
        this.cy = f32(oy + ey);
        this.cz = f32(oz + ez);
        this.radius = f32(Math.sqrt(ex * ex + ey * ey + ez * ez));
    }

    get nodes(): number {
        return this.value.length;
    }

    /**
     * The signed distance at a bone-local point, measured on the triangles themselves wherever the grid is within two cells of the surface (the game's
     * {@code closeDistance}): the grid is too coarse for a thin part. Inside is told by rays along the three axes, two of three crossing the surface an odd number of
     * times. For a few points (the bones of a wrap), not for every vertex
     */
    closeDistance(x: number, y: number, z: number): number {
        const grid = this.distance(x, y, z);
        const count = this.triangles.length / 9;

        if (count === 0 || Math.abs(grid) > 2 * this.cell) return grid;

        const t = this.triangles;
        let best = Number.MAX_VALUE;

        for (let tri = 0; tri < count; tri++) {
            const b = tri * 9;

            best = Math.min(best, closestPoint2(x, y, z, t[b], t[b + 1], t[b + 2], t[b + 3], t[b + 4], t[b + 5], t[b + 6], t[b + 7], t[b + 8]));
        }

        const d = Math.sqrt(best);
        const inside = this.crossings(x, y, z, 0) + this.crossings(x, y, z, 1) + this.crossings(x, y, z, 2) >= 2;

        return f32(inside ? -d : d);
    }

    /** 1 if a ray from the point along {@code +axis} crosses the surface an odd number of times, else 0 (nudged off edges and corners as the grid's rays are) */
    private crossings(x: number, y: number, z: number, axis: number): number {
        const u = (axis + 1) % 3;
        const v = (axis + 2) % 3;
        const p = [x, y, z];
        const pu = p[u] + this.cell * 0.0173;
        const pv = p[v] + this.cell * 0.0291;
        const t = this.triangles;
        let hits = 0;

        for (let b = 0; b < t.length; b += 9) {
            const u0 = t[b + u];
            const u1 = t[b + 3 + u];
            const u2 = t[b + 6 + u];
            const v0 = t[b + v];
            const v1 = t[b + 3 + v];
            const v2 = t[b + 6 + v];
            const area = (u1 - u0) * (v2 - v0) - (u2 - u0) * (v1 - v0);

            if (Math.abs(area) < 1e-12) continue;

            const w0 = ((u1 - pu) * (v2 - pv) - (u2 - pu) * (v1 - pv)) / area;
            const w1 = ((u2 - pu) * (v0 - pv) - (u0 - pu) * (v2 - pv)) / area;
            const w2 = 1 - w0 - w1;

            if (w0 < 0 || w1 < 0 || w2 < 0) continue;

            if (w0 * t[b + axis] + w1 * t[b + 3 + axis] + w2 * t[b + 6 + axis] > p[axis]) hits++;
        }

        return hits & 1;
    }

    /** The signed distance at a bone-local point, the band when it is outside the grid */
    distance(x: number, y: number, z: number): number {
        const fx = (x - this.ox) / this.cell;
        const fy = (y - this.oy) / this.cell;
        const fz = (z - this.oz) / this.cell;

        if (fx < 0 || fy < 0 || fz < 0 || fx >= this.nx - 1 || fy >= this.ny - 1 || fz >= this.nz - 1) return this.band;

        const i = Math.floor(fx);
        const j = Math.floor(fy);
        const k = Math.floor(fz);
        const tx = fx - i;
        const ty = fy - j;
        const tz = fz - k;
        const s = (k * this.ny + j) * this.nx + i;
        const ys = this.nx;
        const zs = this.nx * this.ny;
        const v = this.value;
        const c00 = v[s] + (v[s + 1] - v[s]) * tx;
        const c10 = v[s + ys] + (v[s + ys + 1] - v[s + ys]) * tx;
        const c01 = v[s + zs] + (v[s + zs + 1] - v[s + zs]) * tx;
        const c11 = v[s + ys + zs] + (v[s + ys + zs + 1] - v[s + ys + zs]) * tx;
        const c0 = c00 + (c10 - c00) * ty;
        const c1 = c01 + (c11 - c01) * ty;

        return c0 + (c1 - c0) * tz;
    }

    /**
     * The signed distance at a bone-local point and, in {@code normal}, the unit direction in which it grows (out of the surface). The normal is left alone and the
     * distance is the band when the point is outside the grid
     */
    distanceAndNormal(x: number, y: number, z: number, normal: number[]): number {
        const fx = (x - this.ox) / this.cell;
        const fy = (y - this.oy) / this.cell;
        const fz = (z - this.oz) / this.cell;

        if (fx < 0 || fy < 0 || fz < 0 || fx >= this.nx - 1 || fy >= this.ny - 1 || fz >= this.nz - 1) return this.band;

        const i = Math.floor(fx);
        const j = Math.floor(fy);
        const k = Math.floor(fz);
        const tx = fx - i;
        const ty = fy - j;
        const tz = fz - k;
        const s = (k * this.ny + j) * this.nx + i;
        const ys = this.nx;
        const zs = this.nx * this.ny;
        const v = this.value;
        const v000 = v[s];
        const v100 = v[s + 1];
        const v010 = v[s + ys];
        const v110 = v[s + ys + 1];
        const v001 = v[s + zs];
        const v101 = v[s + zs + 1];
        const v011 = v[s + ys + zs];
        const v111 = v[s + ys + zs + 1];

        // the analytic gradient of the trilinear blend
        const gx = ((v100 - v000) * (1 - ty) + (v110 - v010) * ty) * (1 - tz) + ((v101 - v001) * (1 - ty) + (v111 - v011) * ty) * tz;
        const gy = ((v010 - v000) * (1 - tx) + (v110 - v100) * tx) * (1 - tz) + ((v011 - v001) * (1 - tx) + (v111 - v101) * tx) * tz;
        const gz = ((v001 - v000) * (1 - tx) + (v101 - v100) * tx) * (1 - ty) + ((v011 - v010) * (1 - tx) + (v111 - v110) * tx) * ty;
        const len = Math.sqrt(gx * gx + gy * gy + gz * gz);

        if (len > 1e-9) {
            normal[0] = gx / len;
            normal[1] = gy / len;
            normal[2] = gz / len;
        }
        else {
            // deep inside, where the field is flat: away from the middle of the grid
            const dx = x - this.cx;
            const dy = y - this.cy;
            const dz = z - this.cz;
            const dl = Math.sqrt(dx * dx + dy * dy + dz * dz);

            normal[0] = dl > 1e-9 ? dx / dl : 0;
            normal[1] = dl > 1e-9 ? dy / dl : 1;
            normal[2] = dl > 1e-9 ? dz / dl : 0;
        }

        const c00 = v000 + (v100 - v000) * tx;
        const c10 = v010 + (v110 - v010) * tx;
        const c01 = v001 + (v101 - v001) * tx;
        const c11 = v011 + (v111 - v011) * tx;
        const c0 = c00 + (c10 - c00) * ty;
        const c1 = c01 + (c11 - c01) * ty;

        return c0 + (c1 - c0) * tz;
    }
}

/**
 * @param triangles Nine numbers a triangle (three corners, x y z each), in the space the field is wanted in (blocks)
 * @param band How far from the surface the field is meaningful, blocks
 * @param maxDim The most cells along the longest side
 */
export function buildMeshSdf(triangles: Float32Array, count: number, band = BAND, maxDim = MAX_DIM): MeshSdf | null {
    if (count <= 0) return null;

    const lo = [Infinity, Infinity, Infinity];
    const hi = [-Infinity, -Infinity, -Infinity];

    for (let i = 0; i < count * 9; i += 3) {
        for (let a = 0; a < 3; a++) {
            lo[a] = Math.min(lo[a], triangles[i + a]);
            hi[a] = Math.max(hi[a], triangles[i + a]);
        }
    }

    let extent = 0;

    for (let a = 0; a < 3; a++) extent = Math.max(extent, f32(hi[a] - lo[a] + 2 * band));

    const cell = f32(Math.max(MIN_CELL, f32(extent / Math.max(8, maxDim))));
    const ox = f32(lo[0] - band);
    const oy = f32(lo[1] - band);
    const oz = f32(lo[2] - band);
    const nx = Math.ceil(f32(f32(hi[0] - lo[0] + 2 * band) / cell)) + 1;
    const ny = Math.ceil(f32(f32(hi[1] - lo[1] + 2 * band) / cell)) + 1;
    const nz = Math.ceil(f32(f32(hi[2] - lo[2] + 2 * band) / cell)) + 1;
    const dist2 = new Float32Array(nx * ny * nz).fill(band * band);

    nearest(triangles, count, ox, oy, oz, cell, nx, ny, nz, band, dist2);

    const votes = new Uint8Array(dist2.length);

    for (const axis of [0, 1, 2]) vote(triangles, count, ox, oy, oz, cell, nx, ny, nz, votes, axis);

    const value = dist2;

    for (let i = 0; i < value.length; i++) {
        const d = Math.sqrt(dist2[i]);

        value[i] = votes[i] >= 2 ? -d : d;
    }

    return new MeshSdf(ox, oy, oz, cell, nx, ny, nz, value, band, triangles.slice(0, count * 9));
}

function nearest(t: Float32Array, count: number, ox: number, oy: number, oz: number, cell: number, nx: number, ny: number, nz: number, band: number, dist2: Float32Array): void {
    const origin = [ox, oy, oz];
    const size = [nx, ny, nz];
    const from = [0, 0, 0];
    const to = [0, 0, 0];

    for (let tri = 0; tri < count; tri++) {
        const b = tri * 9;

        for (let a = 0; a < 3; a++) {
            const lo = f32(Math.min(t[b + a], t[b + 3 + a], t[b + 6 + a]) - band);
            const hi = f32(Math.max(t[b + a], t[b + 3 + a], t[b + 6 + a]) + band);

            from[a] = Math.max(0, Math.floor((lo - origin[a]) / cell));
            to[a] = Math.min(size[a] - 1, Math.ceil((hi - origin[a]) / cell));
        }

        for (let k = from[2]; k <= to[2]; k++) {
            const pz = oz + k * cell;

            for (let j = from[1]; j <= to[1]; j++) {
                const py = oy + j * cell;
                const row = (k * ny + j) * nx;

                for (let i = from[0]; i <= to[0]; i++) {
                    const d2 = closestPoint2(ox + i * cell, py, pz, t[b], t[b + 1], t[b + 2], t[b + 3], t[b + 4], t[b + 5], t[b + 6], t[b + 7], t[b + 8]);

                    if (d2 < dist2[row + i]) dist2[row + i] = d2;
                }
            }
        }
    }
}

/** The squared distance from p to triangle abc (Ericson, Real-Time Collision Detection 5.1.5) */
export function closestPoint2(px: number, py: number, pz: number, ax: number, ay: number, az: number, bx: number, by: number, bz: number, cx: number, cy: number, cz: number): number {
    const d = (x: number, y: number, z: number): number => (px - x) * (px - x) + (py - y) * (py - y) + (pz - z) * (pz - z);
    const abx = bx - ax;
    const aby = by - ay;
    const abz = bz - az;
    const acx = cx - ax;
    const acy = cy - ay;
    const acz = cz - az;
    const apx = px - ax;
    const apy = py - ay;
    const apz = pz - az;
    const d1 = abx * apx + aby * apy + abz * apz;
    const d2 = acx * apx + acy * apy + acz * apz;

    if (d1 <= 0 && d2 <= 0) return d(ax, ay, az);

    const bpx = px - bx;
    const bpy = py - by;
    const bpz = pz - bz;
    const d3 = abx * bpx + aby * bpy + abz * bpz;
    const d4 = acx * bpx + acy * bpy + acz * bpz;

    if (d3 >= 0 && d4 <= d3) return d(bx, by, bz);

    const vc = d1 * d4 - d3 * d2;

    if (vc <= 0 && d1 >= 0 && d3 <= 0) {
        const v = d1 / (d1 - d3);

        return d(ax + abx * v, ay + aby * v, az + abz * v);
    }

    const cpx = px - cx;
    const cpy = py - cy;
    const cpz = pz - cz;
    const d5 = abx * cpx + aby * cpy + abz * cpz;
    const d6 = acx * cpx + acy * cpy + acz * cpz;

    if (d6 >= 0 && d5 <= d6) return d(cx, cy, cz);

    const vb = d5 * d2 - d1 * d6;

    if (vb <= 0 && d2 >= 0 && d6 <= 0) {
        const w = d2 / (d2 - d6);

        return d(ax + acx * w, ay + acy * w, az + acz * w);
    }

    const va = d3 * d6 - d5 * d4;

    if (va <= 0 && (d4 - d3) >= 0 && (d5 - d6) >= 0) {
        const w = (d4 - d3) / ((d4 - d3) + (d5 - d6));

        return d(bx + (cx - bx) * w, by + (cy - by) * w, bz + (cz - bz) * w);
    }

    const denom = 1 / (va + vb + vc);
    const v = vb * denom;
    const w = vc * denom;

    return d(ax + abx * v + acx * w, ay + aby * v + acy * w, az + abz * v + acz * w);
}

/** Adds one to {@code votes} at every node a ray along {@code axis} from outside the grid reaches after crossing the surface an odd number of times */
function vote(t: Float32Array, count: number, ox: number, oy: number, oz: number, cell: number, nx: number, ny: number, nz: number, votes: Uint8Array, axis: number): void {
    const u = (axis + 1) % 3;
    const v = (axis + 2) % 3;
    const origin = [ox, oy, oz];
    const size = [nx, ny, nz];
    const nu = size[u];
    const nv = size[v];
    const na = size[axis];
    const hits: number[][] = new Array(nu * nv);
    // the rays are nudged off the lattice, so one never runs exactly along an edge or through a corner that two triangles share
    const ju = cell * 0.0173;
    const jv = cell * 0.0291;

    for (let tri = 0; tri < count; tri++) {
        const b = tri * 9;
        const a0 = t[b + axis];
        const a1 = t[b + 3 + axis];
        const a2 = t[b + 6 + axis];
        const u0 = t[b + u];
        const u1 = t[b + 3 + u];
        const u2 = t[b + 6 + u];
        const v0 = t[b + v];
        const v1 = t[b + 3 + v];
        const v2 = t[b + 6 + v];
        const area = (u1 - u0) * (v2 - v0) - (u2 - u0) * (v1 - v0);

        if (Math.abs(area) < 1e-12) continue;

        const j0 = Math.max(0, Math.ceil((Math.min(u0, u1, u2) - origin[u] - ju) / cell));
        const j1 = Math.min(nu - 1, Math.floor((Math.max(u0, u1, u2) - origin[u] - ju) / cell));
        const k0 = Math.max(0, Math.ceil((Math.min(v0, v1, v2) - origin[v] - jv) / cell));
        const k1 = Math.min(nv - 1, Math.floor((Math.max(v0, v1, v2) - origin[v] - jv) / cell));

        for (let k = k0; k <= k1; k++) {
            const pv = origin[v] + k * cell + jv;

            for (let j = j0; j <= j1; j++) {
                const pu = origin[u] + j * cell + ju;
                const w0 = ((u1 - pu) * (v2 - pv) - (u2 - pu) * (v1 - pv)) / area;
                const w1 = ((u2 - pu) * (v0 - pv) - (u0 - pu) * (v2 - pv)) / area;
                const w2 = 1 - w0 - w1;

                if (w0 < 0 || w1 < 0 || w2 < 0) continue;

                (hits[k * nu + j] ??= []).push(f32(w0 * a0 + w1 * a1 + w2 * a2));
            }
        }
    }

    for (let k = 0; k < nv; k++) {
        for (let j = 0; j < nu; j++) {
            const list = hits[k * nu + j];

            if (!list) continue;

            list.sort((x, y) => x - y);

            let passed = 0;

            for (let a = 0; a < na; a++) {
                const at = f32(origin[axis] + a * cell);

                while (passed < list.length && list[passed] < at) passed++;

                if ((passed & 1) === 1) votes[axis === 0 ? (k * ny + j) * nx + a : axis === 1 ? (j * ny + a) * nx + k : (a * ny + k) * nx + j]++;
            }
        }
    }
}

/**
 * The field of one bone's own geometry, as the game makes it ({@code ModelSdfs.buildBone}), or null if the bone is too small to be worth a shape
 *
 * @param triangles Nine numbers a triangle, bone-local blocks (relative to the bone's pivot)
 */
export function buildBoneSdf(triangles: Float32Array): MeshSdf | null {
    const count = Math.floor(triangles.length / 9);

    if (count === 0) return null;

    const lo = [Infinity, Infinity, Infinity];
    const hi = [-Infinity, -Infinity, -Infinity];

    for (let i = 0; i < count * 9; i += 3) {
        for (let a = 0; a < 3; a++) {
            lo[a] = Math.min(lo[a], triangles[i + a]);
            hi[a] = Math.max(hi[a], triangles[i + a]);
        }
    }

    const extent = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) * 16;

    return extent < MIN_EXTENT ? null : buildMeshSdf(triangles, count);
}
