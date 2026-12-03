import { checkPhysics, encodePhysicsSection } from '../../ts/physics/config';
import { Placed } from '../../ts/physics/solvers';
import { easeOffset, feelsBones, readWrap, smoothRow, WrapDrag, wrapDrag, WrapSolver, wrapOutward, wrapPush, wrapSpread, wrapsBone } from '../../ts/physics/wrap';
import { V3 } from '../../ts/physics/solvers';

/** A rod along z through the origin */
function rod(radius: number): Placed {
    return { shape: 'capsule', p: [0, 0, -1], q: [0, 0, 1], radius, half: [0, 0, 0], axes: [[1, 0, 0], [0, 1, 0], [0, 0, 1]] };
}

const X: V3 = [1, 0, 0];

describe('wrapPush', () => {
    it('walks a point inside out along its way to the surface plus the margin', () => {
        const move = wrapPush([rod(0.03)], [0.01, 0, 0], X, 0.002, 0.05)!;

        expect(move[0]).toBeCloseTo(0.032 - 0.01, 9);
        expect(move[1]).toBeCloseTo(0, 9);
        expect(move[2]).toBeCloseTo(0, 9);
    });

    it('goes its own way, not the way to the nearest surface', () => {
        const move = wrapPush([rod(0.03)], [0, 0.02, 0], X, 0.002, 0.05)!;

        expect(move[0]).toBeCloseTo(Math.sqrt(0.032 * 0.032 - 0.02 * 0.02), 4);
        expect(move[1]).toBeCloseTo(0, 9);
    });

    it('leaves a point that is clear, or has nothing near it', () => {
        expect(wrapPush([rod(0.03)], [0.04, 0, 0], X, 0.002, 0.05)).toBeNull();
        expect(wrapPush([], [0, 0, 0], X, 0.002, 0.05)).toBeNull();
    });

    it('never moves a point more than the limit', () => {
        const move = wrapPush([rod(0.5)], [0.01, 0, 0], X, 0.002, 0.05)!;

        expect(Math.hypot(move[0], move[1], move[2])).toBeCloseTo(0.05, 9);
    });
});

describe('wrapOutward', () => {
    // an opening in the x-y plane, entered along z: a row at x = -0.01 and one at x = +0.01, each from y = -0.03 to y = +0.03
    const rows = [[0, 1, 2], [3, 4, 5]];
    const flat: V3[] = [[-0.01, -0.03, 0], [-0.01, 0, 0], [-0.01, 0.03, 0], [0.01, -0.03, 0], [0.01, 0, 0], [0.01, 0.03, 0]];

    it('sends every bone of a row straight across to its own side, not along the opening', () => {
        const out = wrapOutward(flat, rows);

        for (let i = 0; i < 6; i++) {
            expect(out[i][0]).toBeCloseTo(i < 3 ? -1 : 1, 9);
            expect(out[i][1]).toBeCloseTo(0, 9);
            expect(out[i][2]).toBeCloseTo(0, 9);
        }
    });

    it('sends a bone in no row to the side it is on, and one on the middle out from the middle', () => {
        const out = wrapOutward([...flat, [0.006, 0.05, 0], [0, 0.06, 0]], rows);

        expect(out[6][0]).toBeCloseTo(1, 9);
        expect(out[7][1]).toBeCloseTo(1, 3);
    });

    it('sends the bones of a curved row square to the row where each is', () => {
        const curved: V3[] = [[-0.01, -0.03, 0.01], [-0.01, 0, 0], [-0.01, 0.03, 0.01], [0.01, -0.03, 0.01], [0.01, 0, 0], [0.01, 0.03, 0.01]];
        const out = wrapOutward(curved, rows);

        for (let i = 0; i < 6; i++) expect(out[i][0]).toBeCloseTo(i < 3 ? -1 : 1, 9);
    });
});

describe('smoothRow', () => {
    it('carries the bigger push along a row and never lowers one', () => {
        const moves: V3[] = [[0, 0, 0], [0.04, 0, 0], [0, 0, 0], [0.04, 0, 0], [0.05, 0, 0]];

        smoothRow(moves, [0, 1, 2, 3, 4], 0.5);

        expect(moves[0][0]).toBeCloseTo(0.02, 9);
        expect(moves[1][0]).toBeCloseTo(0.04, 9);
        expect(moves[2][0]).toBeCloseTo(0.02, 9);
        expect(moves[3][0]).toBeCloseTo(0.04, 9);
        expect(moves[4][0]).toBeCloseTo(0.05, 9);
    });
});

describe('easeOffset', () => {
    const params = readWrap({ open: 30, close: 5 });

    it('gives way faster than it closes', () => {
        const offset: V3 = [0, 0, 0];

        for (let i = 0; i < 6; i++) easeOffset(offset, [0.03, 0, 0], params, 1 / 60);

        const opened = offset[0];

        expect(opened).toBeGreaterThan(0.015);

        for (let i = 0; i < 6; i++) easeOffset(offset, [0, 0, 0], params, 1 / 60);

        expect(offset[0]).toBeGreaterThan(opened * 0.4);
    });
});

describe('readWrap', () => {
    it('has the game defaults and limits', () => {
        const p = readWrap({ bones: ['front*'], smooth: 4, weight: -1 });

        expect(p.margin).toBeCloseTo(0.003, 9);
        expect(p.reach).toBeCloseTo(0.12, 9);
        expect(p.maxMove).toBeCloseTo(0.06, 9);
        expect(p.smooth).toBe(1);
        expect(p.weight).toBe(0);
        expect(p.collidesWith).toEqual(['other']);
        expect(wrapsBone(p, 'frontL1')).toBe(true);
        expect(wrapsBone(p, 'back')).toBe(false);
    });
});

describe('WrapSolver', () => {
    it('pushes the bones of a row aside from a body between them, and lets them go when it leaves', () => {
        const solver = new WrapSolver(new Map([['lips', readWrap({ bones: ['L', 'R'], margin: 0.002, maxMove: 0.05 })]]));
        const positions = new Map<string, V3>([['L', [0.0066, 0, 0]], ['R', [-0.0066, 0, 0]]]);

        for (let i = 0; i < 90; i++) solver.step(positions, layer => (layer === 'other' ? [rod(0.03)] : []), i / 60);

        // each lies on the 0.03 body: it moves 0.03 + 0.002 - 0.0066
        expect(solver.offset('L')[0]).toBeCloseTo(0.0254, 3);
        expect(solver.offset('R')[0]).toBeCloseTo(-0.0254, 3);

        for (let i = 90; i < 330; i++) solver.step(positions, () => [], i / 60);

        expect(solver.offset('L')[0]).toBeCloseTo(0, 4);
    });

    it('is given the time, not the time since the last step, and eases by the frame between, as the game does', () => {
        const solver = new WrapSolver(new Map([['lips', readWrap({ bones: ['L', 'R'], margin: 0.002, maxMove: 0.05, open: 25 })]]));
        const positions = new Map<string, V3>([['L', [0.0066, 0, 0]], ['R', [-0.0066, 0, 0]]]);
        const body = (layer: string) => (layer === 'other' ? [rod(0.03)] : []);

        // far into an animation: the first step only takes the time, the next eases by 1/60 s of it
        solver.step(positions, body, 12.5);
        expect(solver.offset('L')[0]).toBe(0);

        solver.step(positions, body, 12.5 + 1 / 60);
        expect(solver.offset('L')[0]).toBeCloseTo(0.0254 * (1 - Math.exp(-25 / 60)), 5);

        // a long gap is taken as a tenth of a second at most, and going back in time as none
        const before = solver.offset('L')[0];

        solver.step(positions, body, 3);
        expect(solver.offset('L')[0]).toBe(before);
    });

    it('drags a bone with a part sliding through it, by the same amount whatever time the animation is at', () => {
        const run = (start: number) => {
            const solver = new WrapSolver(new Map([['lips', readWrap({ bones: ['L', 'R'], margin: 0.002, maxMove: 0.05, drag: 1, dragMax: 0.03, dragReturn: 4 })]]));
            const positions = new Map<string, V3>([['L', [0.0066, 0, 0]], ['R', [-0.0066, 0, 0]]]);

            for (let i = 0; i < 30; i++) {
                const part: Placed = { ...rod(0.03), p: [0, 0, -1 + 0.001 * i], q: [0, 0, 1 + 0.001 * i], bones: ['shaft'] };

                solver.step(positions, layer => (layer === 'other' ? [part] : []), start + i / 60);
            }

            return solver.offset('L')[2];
        };

        expect(run(0)).toBeGreaterThan(0.005);
        expect(run(40)).toBeCloseTo(run(0), 9);
    });
});

describe('the wrap section of a physics document', () => {
    const text = JSON.stringify({ wrap: { lips: { bones: ['front*'], rows: [['frontL1', 'frontL2']], margin: 0.003, bogus: 1 }, empty: {} } });

    it('is checked: unknown keys, a wrap naming no bones, and rows naming bones the model lacks', () => {
        const check = checkPhysics(text, ['frontL1']);

        expect(check.wraps).toBe(2);
        expect(check.warnings.some(w => w.includes('unknown key "bogus"'))).toBe(true);
        expect(check.warnings.some(w => w.includes('names no bones'))).toBe(true);
        expect(check.warnings.some(w => w.includes('"frontL2"'))).toBe(true);
    });

    it('is a section on its own', () => {
        expect(encodePhysicsSection(text)).not.toBeNull();
    });
});

describe('collideBones', () => {
    it('keeps only the shapes on those bones and the bones under them', () => {
        const all = readWrap({});
        const part = readWrap({ collideBones: ['shaft'] });

        expect(feelsBones(all, ['torso'])).toBe(true);
        expect(feelsBones(all, undefined)).toBe(true);
        expect(feelsBones(part, ['shaft', 'middle'])).toBe(true);
        expect(feelsBones(part, ['tip', 'shaft', 'middle'])).toBe(true);
        expect(feelsBones(part, ['side', 'middle'])).toBe(false);
        expect(feelsBones(part, undefined)).toBe(false);
    });

    it('is a known key of a wrap', () => {
        const check = checkPhysics(JSON.stringify({ wrap: { lips: { bones: ['front*'], collideBones: ['shaft'] } } }), ['front1']);

        expect(check.warnings.some(w => w.includes('collideBones'))).toBe(false);
    });
});

describe('wrapDrag', () => {
    /** The rod moved dz along its own axis: a part sliding in and out of an opening */
    const slid = (dz: number): Placed => ({ ...rod(0.03), p: [0, 0, -1 + dz], q: [0, 0, 1 + dz], bones: ['shaft'] });
    const dragging = (drag: number) => readWrap({ margin: 0.002, drag, dragMax: 0.02, dragReturn: 4 });
    const point: V3 = [0.032, 0, 0];

    it('carries a bone on a part along with it, never across, within dragMax, and lets go once it stops', () => {
        const drag = new WrapDrag();

        wrapDrag(drag, [slid(0)], point, X, dragging(0.5), 1 / 60);
        expect(drag.offset[2]).toBeCloseTo(0, 12);

        wrapDrag(drag, [slid(0.004)], point, X, dragging(0.5), 1 / 60);
        expect(drag.offset[2]).toBeCloseTo(0.002, 6);
        expect(drag.offset[0]).toBeCloseTo(0, 9);

        for (let f = 2; f < 60; f++) wrapDrag(drag, [slid(0.004 * f)], point, X, dragging(0.5), 1 / 60);

        expect(drag.offset[2]).toBeCloseTo(0.02, 6);

        for (let f = 0; f < 120; f++) wrapDrag(drag, [slid(0.004 * 59)], point, X, dragging(0.5), 1 / 60);

        expect(Math.abs(drag.offset[2])).toBeLessThan(1e-4);
    });

    it('carries nothing when off, when the bone is not on the part, or when the part jumped', () => {
        const off = new WrapDrag();
        const far = new WrapDrag();
        const jump = new WrapDrag();

        for (let f = 0; f < 10; f++) {
            wrapDrag(off, [slid(0.004 * f)], point, X, dragging(0), 1 / 60);
            wrapDrag(far, [slid(0.004 * f)], [0.06, 0, 0], X, dragging(1), 1 / 60);
        }

        wrapDrag(jump, [slid(0)], point, X, dragging(1), 1 / 60);
        wrapDrag(jump, [slid(0.2)], point, X, dragging(1), 1 / 60);

        expect(off.offset[2]).toBe(0);
        expect(far.offset[2]).toBe(0);
        expect(jump.offset[2]).toBe(0);
    });

    it('gives way to a shape on a hidden bone only when the wrap asks for hidden parts', () => {
        const hiddenRod: Placed = { ...rod(0.03), hidden: true };
        const run = (collideHidden: boolean) => {
            const solver = new WrapSolver(new Map([['lips', readWrap({ bones: ['L', 'R'], rows: [['L'], ['R']], margin: 0.002, maxMove: 0.05, collideHidden })]]));
            const positions = new Map<string, V3>([['L', [0.0066, 0, 0]], ['R', [-0.0066, 0, 0]]]);

            for (let i = 0; i < 90; i++) solver.step(positions, layer => (layer === 'other' ? [hiddenRod] : []), i / 60);

            return solver.offset('L')[0];
        };

        expect(run(false)).toBe(0);
        expect(run(true)).toBeCloseTo(0.0254, 3);
    });

    it('is read as the game reads it, off unless asked for', () => {
        const p = readWrap({ drag: 0.6, dragMax: 0.025, dragReturn: 3 });

        expect([p.drag, p.dragMax, p.dragReturn]).toEqual([0.6, 0.025, 3]);
        expect(readWrap({}).drag).toBe(0);
        expect(readWrap({}).collideHidden).toBe(false);
        expect(readWrap({ collideHidden: true }).collideHidden).toBe(true);
        expect(readWrap({ collideHidden: 'yes' }).collideHidden).toBe(false);
        expect(readWrap({}).dragFalloff).toBe(0);
        expect(readWrap({ dragFalloff: 0.08 }).dragFalloff).toBe(0.08);
        expect(readWrap({ dragFalloff: -1 }).dragFalloff).toBe(0);
    });
});

describe('wrapSpread', () => {
    it('carries the bones round a dragged one less the farther they are, as the game does', () => {
        const drags: V3[] = [[0, 0, 0.02], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0]];
        const points: V3[] = [[0, 0, 0], [0, 0.025, 0], [0, 0.05, 0], [0, 0.075, 0], [0, 0.1, 0]];
        const out = wrapSpread(drags, points, 0.1);

        expect(out.map(d => d[2])).toEqual([0.02, 0.02 * 0.84375, 0.01, 0.02 * 0.15625, 0].map(v => expect.closeTo(v, 9)));
        expect(drags[1][2]).toBe(0);
    });

    it('takes the farthest-carrying drag, not a sum, and is off at 0', () => {
        const drags: V3[] = [[0, 0, 0.02], [0, 0, 0], [0, 0, 0.02], [0, 0, 0.01]];
        const points: V3[] = [[0, -0.01, 0], [0, 0, 0], [0, 0.01, 0], [0, 0.011, 0]];
        const out = wrapSpread(drags, points, 0.1);

        expect(out[1][2]).toBeLessThan(0.02);
        expect(out[1][2]).toBeGreaterThan(0.019);
        expect(out[3][2]).toBeGreaterThan(0.019);
        expect(wrapSpread(drags, points, 0)[1][2]).toBe(0);
    });

    it('carries a wrap bone off the part along with the dragged ones in a step', () => {
        const run = (dragFalloff: number) => {
            const solver = new WrapSolver(new Map([['lips', readWrap({ bones: ['L', 'R', 'U'], rows: [['L'], ['R']], margin: 0.002, maxMove: 0.05, drag: 1, dragMax: 0.03, dragReturn: 4, dragFalloff })]]));
            // U is above the opening, off the part
            const positions = new Map<string, V3>([['L', [0.0066, 0, 0]], ['R', [-0.0066, 0, 0]], ['U', [0, 0.06, 0]]]);

            for (let i = 0; i < 30; i++) {
                const part: Placed = { ...rod(0.03), p: [0, 0, -1 + 0.001 * i], q: [0, 0, 1 + 0.001 * i], bones: ['shaft'] };

                solver.step(positions, layer => (layer === 'other' ? [part] : []), i / 60);
            }

            return [solver.offset('L')[2], solver.offset('U')[2]];
        };

        const [cutL, cutU] = run(0);
        const [spreadL, spreadU] = run(0.1);

        expect(cutU).toBe(0);
        expect(spreadU).toBeGreaterThan(0.001);
        expect(spreadU).toBeLessThan(spreadL);
        expect(spreadL).toBeCloseTo(cutL, 9);
    });
});
