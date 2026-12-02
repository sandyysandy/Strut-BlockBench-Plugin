/**
 * Apertures: a bone that is a ring round an opening, which stretches to fit whatever another body puts through it and moves to where that body is. A port of the game's
 * {@code ApertureParams} and {@code ApertureSolver}, so the preview shows what the game does. Everything is in one space (the world, blocks). No Blockbench globals
 */

import { Placed, V3 } from './solvers';

export const APERTURE_KEYS = ['axis', 'centre', 'center', 'radius', 'wall', 'maxScale', 'follow', 'keep', 'reach', 'open', 'close', 'weight', 'collidesWith'];

export interface ApertureParams {
    readonly axis: number;
    readonly centre: V3;
    readonly radius: number;
    readonly wall: number;
    readonly maxScale: number;
    readonly follow: number;
    readonly keep: number;
    readonly reach: number;
    readonly open: number;
    readonly close: number;
    readonly weight: number;
    readonly collidesWith: readonly string[];
}

const clamp01 = (v: number): number => Math.max(0, Math.min(1, v));

function number(value: unknown, fallback: number): number {
    return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function positive(value: unknown, fallback: number): number {
    const n = number(value, fallback);

    return n > 0 ? n : fallback;
}

/** One apertures entry as the game reads it (the same defaults and limits) */
export function readAperture(value: Record<string, any>): ApertureParams {
    const axis = typeof value.axis === 'string' ? ['x', 'y', 'z'].indexOf(value.axis.toLowerCase()) : 2;
    const centre = value.centre ?? value.center;

    return {
        axis: axis < 0 ? 2 : axis,
        centre: Array.isArray(centre) && centre.length === 3 && centre.every(n => typeof n === 'number') ? [centre[0], centre[1], centre[2]] : [0, 0, 0],
        radius: positive(value.radius, 0.05),
        wall: Math.max(0, number(value.wall, 0.01)),
        maxScale: Math.max(1, number(value.maxScale, 3)),
        follow: clamp01(number(value.follow, 1)),
        keep: clamp01(number(value.keep, 0.5)),
        reach: positive(value.reach, 0.3),
        open: positive(value.open, 18),
        close: positive(value.close, 8),
        weight: clamp01(number(value.weight, 1)),
        collidesWith: Array.isArray(value.collidesWith) ? value.collidesWith.map(String) : ['other'],
    };
}

/** The bone axis across the ring, {@code which} 0 or 1 */
export function across(params: ApertureParams, which: number): number {
    return (params.axis + 1 + which) % 3;
}

export interface ApertureState {
    scaleU: number;
    scaleV: number;
    shiftU: number;
    shiftV: number;
}

export function restState(): ApertureState {
    return { scaleU: 1, scaleV: 1, shiftU: 0, shiftV: 0 };
}

export function stateActive(s: ApertureState): boolean {
    return s.scaleU !== 1 || s.scaleV !== 1 || s.shiftU !== 0 || s.shiftV !== 0;
}

function fromPoint(x: V3, c: V3, gradient: V3): number {
    const dx = x[0] - c[0];
    const dy = x[1] - c[1];
    const dz = x[2] - c[2];
    const d = Math.hypot(dx, dy, dz);

    if (d < 1e-9) {
        gradient[0] = 0;
        gradient[1] = 1;
        gradient[2] = 0;

        return 0;
    }

    gradient[0] = dx / d;
    gradient[1] = dy / d;
    gradient[2] = dz / d;

    return d;
}

/** The distance from a point to a shape (negative inside), with the way out in {@code gradient} */
export function signedDistance(s: Placed, x: V3, gradient: V3): number {
    if (s.shape === 'sphere') return fromPoint(x, s.p, gradient) - s.radius;

    if (s.shape === 'capsule') {
        const ab: V3 = [s.q[0] - s.p[0], s.q[1] - s.p[1], s.q[2] - s.p[2]];
        const len2 = ab[0] * ab[0] + ab[1] * ab[1] + ab[2] * ab[2];
        let t = len2 < 1e-12 ? 0 : ((x[0] - s.p[0]) * ab[0] + (x[1] - s.p[1]) * ab[1] + (x[2] - s.p[2]) * ab[2]) / len2;

        t = Math.max(0, Math.min(1, t));

        return fromPoint(x, [s.p[0] + ab[0] * t, s.p[1] + ab[1] * t, s.p[2] + ab[2] * t], gradient) - s.radius;
    }

    const m = s.axes;
    const d: V3 = [x[0] - s.p[0], x[1] - s.p[1], x[2] - s.p[2]];
    const l = [0, 1, 2].map(a => d[0] * m[a][0] + d[1] * m[a][1] + d[2] * m[a][2]);
    const q = l.map((v, a) => Math.abs(v) - s.half[a]);
    let g: V3;
    let distance: number;

    if (q[0] > 0 || q[1] > 0 || q[2] > 0) {
        g = [Math.max(q[0], 0) * Math.sign(l[0]), Math.max(q[1], 0) * Math.sign(l[1]), Math.max(q[2], 0) * Math.sign(l[2])];
        distance = Math.hypot(g[0], g[1], g[2]);
        g = [g[0] / distance, g[1] / distance, g[2] / distance];
    }
    else {
        distance = Math.max(q[0], q[1], q[2]);
        g = [distance === q[0] ? Math.sign(l[0]) : 0, distance !== q[0] && distance === q[1] ? Math.sign(l[1]) : 0, distance !== q[0] && distance !== q[1] ? Math.sign(l[2]) : 0];

        if (g[0] === 0 && g[1] === 0 && g[2] === 0) g = [0, 1, 0];
    }

    gradient[0] = m[0][0] * g[0] + m[1][0] * g[1] + m[2][0] * g[2];
    gradient[1] = m[0][1] * g[0] + m[1][1] * g[1] + m[2][1] * g[2];
    gradient[2] = m[0][2] * g[0] + m[1][2] * g[1] + m[2][2] * g[2];

    return distance;
}

const EPS = 1e-4;
const STEPS = 32;

function nearest(shapes: readonly Placed[], p: V3, gradient: V3): number {
    let best = Number.MAX_VALUE;
    const g: V3 = [0, 0, 0];

    for (const s of shapes) {
        const d = signedDistance(s, p, g);

        if (d < best) {
            best = d;
            gradient[0] = g[0];
            gradient[1] = g[1];
            gradient[2] = g[2];
        }
    }

    return best;
}

function exit(shapes: readonly Placed[], from: V3, dir: V3, sign: number, cap: number): number {
    const g: V3 = [0, 0, 0];
    let t = 0;

    for (let i = 0; i < STEPS && t < cap; i++) {
        const d = nearest(shapes, [from[0] + dir[0] * sign * t, from[1] + dir[1] * sign * t, from[2] + dir[2] * sign * t], g);

        if (d >= 0) return t;

        t += Math.max(-d, EPS);
    }

    return Math.min(t, cap);
}

/**
 * Measures the union of {@code shapes} across the plane through {@code centre} spanned by the unit vectors {@code u} and {@code v}: {@code [shiftU, shiftV, halfU, halfV]},
 * or null when no body crosses the plane within reach
 */
export function measure(shapes: readonly Placed[], centre: V3, u: V3, v: V3, reach: number): [number, number, number, number] | null {
    if (shapes.length === 0) return null;

    const n: V3 = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
    const p: V3 = [centre[0], centre[1], centre[2]];
    const g: V3 = [0, 0, 0];
    let inside = false;

    for (let i = 0; i < STEPS && !inside; i++) {
        const d = nearest(shapes, p, g);

        if (d <= 0) {
            inside = true;

            break;
        }

        const along = g[0] * n[0] + g[1] * n[1] + g[2] * n[2];
        const gx = g[0] - along * n[0];
        const gy = g[1] - along * n[1];
        const gz = g[2] - along * n[2];
        const length = Math.hypot(gx, gy, gz);

        if (length < 1e-3) return null;

        const step = (d + EPS * 4) / length;

        if (step > reach * 2 + 1e-9 || Math.hypot(p[0] - centre[0], p[1] - centre[1], p[2] - centre[2]) + step > reach) return null;

        p[0] -= gx / length * step;
        p[1] -= gy / length * step;
        p[2] -= gz / length * step;
    }

    if (!inside) return null;

    const cap = reach * 2;
    let halfU = 0;
    let halfV = 0;

    for (let pass = 0; pass < 2; pass++) {
        const pu = exit(shapes, p, u, 1, cap);
        const mu = exit(shapes, p, u, -1, cap);
        const pv = exit(shapes, p, v, 1, cap);
        const mv = exit(shapes, p, v, -1, cap);
        const su = (pu - mu) * 0.5;
        const sv = (pv - mv) * 0.5;

        halfU = (pu + mu) * 0.5;
        halfV = (pv + mv) * 0.5;

        for (let a = 0; a < 3; a++) p[a] += u[a] * su + v[a] * sv;

        if (nearest(shapes, p, g) > 0) {
            for (let a = 0; a < 3; a++) p[a] -= u[a] * su + v[a] * sv;

            break;
        }
    }

    const dx = p[0] - centre[0];
    const dy = p[1] - centre[1];
    const dz = p[2] - centre[2];

    return [dx * u[0] + dy * u[1] + dz * u[2], dx * v[0] + dy * v[1] + dz * v[2], halfU, halfV];
}

function approach(now: number, target: number, rest: number, params: ApertureParams, seconds: number): number {
    const rate = Math.abs(target - rest) > Math.abs(now - rest) ? params.open : params.close;

    return now + (target - now) * (1 - Math.exp(-rate * seconds));
}

/** Eases {@code state} toward the ring {@code measured} asks for (null when nothing is through the ring) */
export function easeRing(state: ApertureState, params: ApertureParams, measured: readonly number[] | null, seconds: number): void {
    let targetU = 1;
    let targetV = 1;
    let shiftU = 0;
    let shiftV = 0;

    if (measured) {
        targetU = Math.max(1, Math.min(params.maxScale, (measured[2] + params.wall) / params.radius));
        targetV = Math.max(1, Math.min(params.maxScale, (measured[3] + params.wall) / params.radius));
        shiftU = measured[0] * params.follow;
        shiftV = measured[1] * params.follow;
    }

    state.scaleU = approach(state.scaleU, targetU, 1, params, seconds);
    state.scaleV = approach(state.scaleV, targetV, 1, params, seconds);
    state.shiftU = approach(state.shiftU, shiftU, 0, params, seconds);
    state.shiftV = approach(state.shiftV, shiftV, 0, params, seconds);

    if (Math.abs(state.scaleU - 1) < 1e-4) state.scaleU = 1;
    if (Math.abs(state.scaleV - 1) < 1e-4) state.scaleV = 1;
    if (Math.abs(state.shiftU) < 1e-6) state.shiftU = 0;
    if (Math.abs(state.shiftV) < 1e-6) state.shiftV = 0;
}
