import { checkPhysics, encodePhysicsSection } from '../../ts/physics/config';
import { Placed } from '../../ts/physics/solvers';
import { easeOffset, readWrap, smoothRow, WrapSolver, wrapPush, wrapsBone } from '../../ts/physics/wrap';
import { V3 } from '../../ts/physics/solvers';

/** A rod along z through the origin */
function rod(radius: number): Placed {
    return { shape: 'capsule', p: [0, 0, -1], q: [0, 0, 1], radius, half: [0, 0, 0], axes: [[1, 0, 0], [0, 1, 0], [0, 0, 1]] };
}

describe('wrapPush', () => {
    it('moves a point inside out to the surface plus the margin', () => {
        const move = wrapPush([rod(0.03)], [0.01, 0, 0], 0.002, 0.1, 0.05)!;

        expect(move[0]).toBeCloseTo(0.032 - 0.01, 9);
        expect(move[1]).toBeCloseTo(0, 9);
        expect(move[2]).toBeCloseTo(0, 9);
    });

    it('leaves a point that is clear, or has nothing near it', () => {
        expect(wrapPush([rod(0.03)], [0.04, 0, 0], 0.002, 0.1, 0.05)).toBeNull();
        expect(wrapPush([], [0, 0, 0], 0.002, 0.1, 0.05)).toBeNull();
    });

    it('never moves a point more than the limit', () => {
        const move = wrapPush([rod(0.5)], [0.01, 0, 0], 0.002, 1, 0.05)!;

        expect(Math.hypot(move[0], move[1], move[2])).toBeCloseTo(0.05, 9);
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

        for (let i = 0; i < 90; i++) solver.step(positions, layer => (layer === 'other' ? [rod(0.03)] : []), 1 / 60);

        // each lies on the 0.03 body: it moves 0.03 + 0.002 - 0.0066
        expect(solver.offset('L')[0]).toBeCloseTo(0.0254, 3);
        expect(solver.offset('R')[0]).toBeCloseTo(-0.0254, 3);

        for (let i = 0; i < 240; i++) solver.step(positions, () => [], 1 / 60);

        expect(solver.offset('L')[0]).toBeCloseTo(0, 4);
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

describe('apertures', () => {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const { measure, easeRing, readAperture, restState, stateActive, signedDistance } = require('../../ts/physics/aperture');
    const X: V3 = [1, 0, 0];
    const Y: V3 = [0, 1, 0];

    function through(x: number, y: number, radius: number): Placed {
        return { shape: 'capsule', p: [x, y, -1], q: [x, y, 1], radius, half: [0, 0, 0], axes: [[1, 0, 0], [0, 1, 0], [0, 0, 1]] };
    }

    it('measures a rod through the middle, off the middle, beside the ring and out of reach', () => {
        const a = measure([through(0, 0, 0.1)], [0, 0, 0], X, Y, 0.3)!;

        expect(a[2]).toBeCloseTo(0.1, 2);
        expect(a[3]).toBeCloseTo(0.1, 2);
        expect(a[0]).toBeCloseTo(0, 2);

        const b = measure([through(0.06, -0.03, 0.1)], [0, 0, 0], X, Y, 0.3)!;

        expect(b[0]).toBeCloseTo(0.06, 1);
        expect(b[1]).toBeCloseTo(-0.03, 1);
        expect(measure([through(0.15, 0, 0.1)], [0, 0, 0], X, Y, 0.3)![0]).toBeCloseTo(0.15, 1);
        expect(measure([through(0.9, 0, 0.1)], [0, 0, 0], X, Y, 0.3)).toBeNull();
        expect(measure([], [0, 0, 0], X, Y, 0.3)).toBeNull();
    });

    it('does not feel a body that never crosses the ring plane', () => {
        const above: Placed = { shape: 'sphere', p: [0, 0, 0.5], q: [0, 0, 0.5], radius: 0.1, half: [0, 0, 0], axes: [[1, 0, 0], [0, 1, 0], [0, 0, 1]] };

        expect(measure([above], [0, 0, 0], X, Y, 0.3)).toBeNull();
    });

    it('widens to the body and goes back when it is gone, never past its limit', () => {
        const params = readAperture({ axis: 'z', radius: 0.04, wall: 0.01, maxScale: 3, open: 30, close: 10 });
        const state = restState();

        for (let i = 0; i < 120; i++) easeRing(state, params, [0.02, 0, 0.1, 0.1], 1 / 60);

        expect(state.scaleU).toBeCloseTo(2.75, 1);
        expect(state.shiftU).toBeCloseTo(0.02, 2);

        for (let i = 0; i < 240; i++) easeRing(state, params, null, 1 / 60);

        expect(stateActive(state)).toBe(false);

        const wide = readAperture({ radius: 0.02, wall: 0, maxScale: 2, open: 60 });

        for (let i = 0; i < 120; i++) easeRing(state, wide, [0, 0, 0.2, 0.2], 1 / 60);

        expect(state.scaleU).toBeCloseTo(2, 1);
    });

    it('reads the game defaults, an axis by letter, and the distance to a box', () => {
        const p = readAperture({ axis: 'y' });

        expect(p.axis).toBe(1);
        expect(p.radius).toBeCloseTo(0.05, 9);
        expect(p.collidesWith).toEqual(['other']);

        const box: Placed = { shape: 'box', p: [0, 0, 0], q: [0, 0, 0], radius: 0, half: [1, 1, 1], axes: [[1, 0, 0], [0, 1, 0], [0, 0, 1]] };
        const g: V3 = [0, 0, 0];

        expect(signedDistance(box, [3, 0, 0], g)).toBeCloseTo(2, 9);
        expect(g[0]).toBeCloseTo(1, 9);
        expect(signedDistance(box, [0.5, 0, 0], g)).toBeCloseTo(-0.5, 9);
    });

    it('is checked in the config and is a section on its own', () => {
        const text = JSON.stringify({ apertures: { ring: { axis: 'q', bogus: 1 } } });
        const check = checkPhysics(text, ['other']);

        expect(check.apertures).toBe(1);
        expect(check.warnings.some(w => w.includes('"ring"') && w.includes('does not have'))).toBe(true);
        expect(check.warnings.some(w => w.includes('unknown key "bogus"'))).toBe(true);
        expect(check.warnings.some(w => w.includes('"axis" is x, y or z'))).toBe(true);
        expect(encodePhysicsSection(text)).not.toBeNull();
    });
});
