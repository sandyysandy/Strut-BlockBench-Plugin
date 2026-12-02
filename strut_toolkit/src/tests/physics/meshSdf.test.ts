import { buildMeshSdf } from '../../ts/physics/meshSdf';
import { closeDistance, Placed, pushOut, signedDistance, V3 } from '../../ts/physics/solvers';
import { wrapPush } from '../../ts/physics/wrap';

/** A box from {@code lo} to {@code hi} as twelve triangles, the corners and faces the game's parity check uses */
function boxTriangles(lo: V3, hi: V3): Float32Array {
    const c: V3[] = [];

    for (let i = 0; i < 8; i++) c.push([i & 4 ? hi[0] : lo[0], i & 2 ? hi[1] : lo[1], i & 1 ? hi[2] : lo[2]]);

    const out: number[] = [];

    for (const f of [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]) {
        for (const tri of [[0, 1, 2], [0, 2, 3]]) for (const k of tri) out.push(...c[f[k]]);
    }

    return new Float32Array(out);
}

describe('MeshSdf', () => {
    const triangles = boxTriangles([-0.1, 0.02, -0.3], [0.4, 0.27, 0.45]);
    const sdf = buildMeshSdf(triangles, triangles.length / 9, 0.25, 64)!;

    it('makes the grid the game makes', () => {
        expect([sdf.nx, sdf.ny, sdf.nz]).toEqual([33, 25, 41]);
        expect(sdf.cell).toBeCloseTo(0.03125, 9);
        expect(sdf.radius).toBeCloseTo(0.8838835, 6);
    });

    // what the game's MeshSdf answers for the same box and points
    const expected: [V3, number, V3][] = [
        [[0.15, 0.145, 0.07], -0.125, [0, 1, 0]],
        [[0.41, 0.1, 0.0], 0.01, [1, 0, 0]],
        [[0.0, 0.3, 0.1], 0.03, [0, 1, 0]],
        [[0.39, 0.26, 0.44], -0.001024, [0.577349, 0.577351, 0.57735]],
        [[-0.2, 0.1, 0.1], 0.1, [-1, 0, 0]],
        [[0.1, 0.1, -0.33], 0.03, [0, 0, -1]],
        [[0.123, 0.2, 0.31], -0.07, [0, 1, 0]],
    ];

    it.each(expected)('at %p reads what the game reads', (p, distance, normal) => {
        const n = [0, 0, 0];

        expect(sdf.distanceAndNormal(p[0], p[1], p[2], n)).toBeCloseTo(distance, 5);

        for (let a = 0; a < 3; a++) expect(n[a]).toBeCloseTo(normal[a], 4);
    });

    it('is a shape the solvers push out of and the wrap lies against', () => {
        // the box turned a quarter about y and moved: its x is the world's -z
        const shape: Placed = {
            shape: 'mesh', q: [1, 2, 3], p: [1 + sdf.cz, 2 + sdf.cy, 3 - sdf.cx], radius: sdf.radius, half: [0, 0, 0],
            axes: [[0, 0, -1], [0, 1, 0], [1, 0, 0]], sdf,
        };
        const g: V3 = [0, 0, 0];

        // 0.01 past the box's +x face (local x 0.41), which is world z 3 - 0.41
        expect(signedDistance(shape, [1 + 0.1, 2 + 0.1, 3 - 0.41], g)).toBeCloseTo(0.01, 5);
        expect(g[2]).toBeCloseTo(-1, 4);

        const ball: V3 = [1 + 0.1, 2 + 0.1, 3 - 0.39];

        expect(pushOut(shape, ball, 0.005)).toBe(true);
        expect(ball[2]).toBeCloseTo(3 - 0.405, 4);

        const move = wrapPush([shape], [1 + 0.1, 2 + 0.1, 3 - 0.39], [0, 0, -1], 0.003, 0.06)!;

        expect(move[2]).toBeCloseTo(-0.013, 4);
        // measured on the triangles near the surface: exactly the face's distance
        expect(closeDistance(shape, [1 + 0.1, 2 + 0.1, 3 - 0.403])).toBeCloseTo(0.003, 6);
        expect(closeDistance(shape, [1 + 0.1, 2 + 0.1, 3 - 0.39])).toBeCloseTo(-0.01, 6);
    });
});
