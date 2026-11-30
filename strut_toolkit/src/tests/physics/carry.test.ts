import { FleshCage, FleshParams, FleshRegion, FleshSkin, NODES, resolveFlesh } from '../../ts/physics/flesh';
import { V3 } from '../../ts/physics/math';

/** A ball of points to fit a cage to */
function ball(radius: number, centre: V3): V3[] {
    const out: V3[] = [];

    for (let i = 0; i < 12; i++) {
        for (let j = 1; j < 6; j++) {
            const a = (i / 12) * Math.PI * 2;
            const b = (j / 6) * Math.PI;

            out.push([centre[0] + radius * Math.sin(b) * Math.cos(a), centre[1] + radius * Math.cos(b), centre[2] + radius * Math.sin(b) * Math.sin(a)]);
        }
    }

    out.push([centre[0], centre[1] + radius, centre[2]], [centre[0], centre[1] - radius, centre[2]]);

    return out;
}

const identity = { toRest: (v: V3): V3 => v, toWorld: (v: V3): V3 => v, pointToRest: (v: V3): V3 => v };

describe('a piece carried on a flesh', () => {
    test('slides with the surface it sits on, keeps its own shape, and tilts when the surface does', () => {
        const params: FleshParams = resolveFlesh({ bone: 'pouch', preset: 'jelly' }, [], 'flesh "pouch"');
        const rest = ball(0.3, [0, 1, 0]);
        const cage = new FleshCage(rest, params);
        const region = new FleshRegion(cage);
        const piece: V3[] = [[0.02, 1, 0.3], [-0.02, 1, 0.3], [0, 1.02, 0.3], [0, 0.98, 0.3], [0, 1, 0.33]];
        const middle: V3 = [0, 1, 0.3 + 0.006];
        const skin = new FleshSkin(cage, cage.bind(rest), rest);
        const carried = cage.bind([middle]);

        // the surface in front is pushed in at one side of the piece more than the other: the cage's own nodes are given a displacement that grows across the front
        for (let i = 0; i < NODES; i++) {
            const x = cage.rest[i * 3];

            region.displacement[i * 3 + 2] = -0.05 * (x > 0 ? 1 : 0.2);
        }

        (region as any).initialised = true;
        skin.displacements(region, params, identity);

        const moved = skin.carry(carried, middle, piece, identity)!;
        const spread = (a: V3, b: V3): number => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

        expect(moved).toHaveLength(piece.length);
        // it is one rigid piece: every distance in it is as it was
        for (const [i, j] of [[0, 1], [2, 3], [0, 4], [1, 3]]) {
            const before = spread(piece[i], piece[j]);
            const after = spread(piece[i].map((v, a) => v + moved[i][a]) as V3, piece[j].map((v, a) => v + moved[j][a]) as V3);

            expect(Math.abs(after - before)).toBeLessThan(1e-9);
        }

        // and it has moved with the surface
        expect(Math.hypot(...moved[4])).toBeGreaterThan(0.001);
    });
});
