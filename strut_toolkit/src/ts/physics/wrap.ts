/**
 * Bones that give way to another body and lie against it: a port of the game's {@code WrapParams} and {@code WrapSolver}, so the preview shows what the game does.
 * Each armature bone is a point; where another body's shape is at it (or nearer than {@code margin}) the bone is moved out until it rests on the surface, and a row
 * of bones carries the bigger push along so a row bends as a curve. No Blockbench globals
 */

import { matches } from './autoColliders';
import { closeDistance, Placed, V3 } from './solvers';

export const WRAP_KEYS = ['bones', 'rows', 'margin', 'reach', 'maxMove', 'smooth', 'open', 'close', 'weight', 'collidesWith', 'collideBones'];
export const WRAP_LAYERS = ['other', 'players', 'mobs'];

export interface WrapParams {
    readonly bones: readonly string[];
    readonly rows: readonly (readonly string[])[];
    readonly margin: number;
    readonly reach: number;
    readonly maxMove: number;
    readonly smooth: number;
    readonly open: number;
    readonly close: number;
    readonly weight: number;
    readonly collidesWith: readonly string[];
    /** When not empty, the only shapes of other bodies given way to are those on these bones or on bones under them (names or patterns): one part of a body */
    readonly collideBones: readonly string[];
}

const clamp = (v: number, lo: number, hi: number): number => Math.max(lo, Math.min(hi, v));

function number(value: unknown, fallback: number): number {
    return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

/** One wrap section entry as the game reads it (the same defaults and limits) */
export function readWrap(value: Record<string, any>): WrapParams {
    const strings = (v: unknown): string[] => Array.isArray(v) ? v.filter((s): s is string => typeof s === 'string') : [];

    return {
        bones: strings(value.bones),
        rows: Array.isArray(value.rows) ? value.rows.map(strings).filter(r => r.length > 0) : [],
        margin: Math.max(0, number(value.margin, 0.003)),
        reach: Math.max(1e-3, number(value.reach, 0.12)),
        maxMove: Math.max(0, number(value.maxMove, 0.06)),
        smooth: clamp(number(value.smooth, 0.35), 0, 1),
        open: number(value.open, 25),
        close: number(value.close, 8),
        weight: clamp(number(value.weight, 1), 0, 1),
        collidesWith: Array.isArray(value.collidesWith) ? strings(value.collidesWith) : ['other'],
        collideBones: strings(value.collideBones),
    };
}

/**
 * Whether a shape on the bones {@code path} (its own first, then each it hangs from; absent for a shape that is not a model's) is given way to: the game's
 * {@code WrapParams.feelsBones}
 */
export function feelsBones(params: WrapParams, path: readonly string[] | undefined): boolean {
    if (params.collideBones.length === 0) return true;

    return !!path && params.collideBones.some(pattern => path.some(bone => matches(pattern, bone)));
}

/** Whether a bone name is one of those a wrap names (a name, or a pattern with {@code *}) */
export function wrapsBone(params: WrapParams, name: string): boolean {
    return params.bones.some(p => matches(p, name)) || params.rows.some(row => row.includes(name));
}

/** The most steps a bone is walked out of the shapes in */
const STEPS = 32;

const dot = (a: readonly number[], b: readonly number[]): number => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

/**
 * Which side of the opening bone {@code i} is on (the game's {@code WrapSolver.sideOf}): +1 for the first row's (the way {@code across} points), -1 for the last
 * row's, 0 for neither. A bone in a row between the first and the last, or in none, is on the side it is offset to from the middle, when that is more than a
 * quarter of the way to a side
 */
function wrapSide(i: number, point: V3, rows: readonly (readonly number[])[], middle: V3, across: V3, gap: number): number {
    for (let r = 0; r < rows.length; r++) {
        if (!rows[r].includes(i)) continue;

        if (r === 0) return 1;

        if (r === rows.length - 1) return -1;
    }

    const offset = ((point[0] - middle[0]) * across[0] + (point[1] - middle[1]) * across[1] + (point[2] - middle[2]) * across[2]) / gap;

    return Math.abs(offset) > gap * 0.125 ? Math.sign(offset) : 0;
}

/** The way along the opening at bone {@code i} (the game's {@code WrapSolver.tangentOf}): along its row, before to after, turned to agree with {@code along} */
function wrapTangent(i: number, points: readonly V3[], rows: readonly (readonly number[])[], along: V3): V3 {
    let t: V3 = [along[0], along[1], along[2]];

    for (const row of rows) {
        for (let k = 0; k < row.length; k++) {
            if (row[k] !== i || row.length < 2) continue;

            const before = row[Math.max(0, k - 1)];
            const after = row[Math.min(row.length - 1, k + 1)];

            t = [points[after][0] - points[before][0], points[after][1] - points[before][1], points[after][2] - points[before][2]];

            if (dot(t, along) < 0) t = [-t[0], -t[1], -t[2]];
        }
    }

    const l = Math.sqrt(dot(t, t));

    return l < 1e-12 ? [0, 0, 0] : [t[0] / l, t[1] / l, t[2] / l];
}

/**
 * The way each bone gives way (the game's {@code WrapSolver.outward}): a bone on a side of the opening (in its first or last row, or offset to a side) goes straight
 * across to that side, square to its row where it is, so the lips part round a part like an eye opening and are not carried along the opening, off the body. Any
 * other bone goes out from the middle of all the bones, across the opening rather than along the way into it. The opening's plane is the one the rows lie in: along
 * the rows, and across from one row to the next
 *
 * @param rows Chains of indices into {@code points}, in order along a row
 */
export function wrapOutward(points: readonly V3[], rows: readonly (readonly number[])[]): V3[] {
    const n = points.length;
    const centre: V3 = [0, 0, 0];

    for (const p of points) for (let a = 0; a < 3; a++) centre[a] += p[a] / n;

    const usable = rows.filter(r => r.length > 0);
    const mean = (row: readonly number[]): V3 => {
        const m: V3 = [0, 0, 0];

        for (const i of row) for (let a = 0; a < 3; a++) m[a] += points[i][a] / row.length;

        return m;
    };
    const across: V3 = [0, 0, 0];
    const along: V3 = [0, 0, 0];

    if (usable.length >= 2) {
        const first = mean(usable[0]);
        const last = mean(usable[usable.length - 1]);

        for (let a = 0; a < 3; a++) across[a] = first[a] - last[a];
    }

    for (const row of usable) {
        if (row.length < 2) continue;

        const d: V3 = [0, 0, 0];

        for (let a = 0; a < 3; a++) d[a] = points[row[row.length - 1]][a] - points[row[0]][a];

        const sign = dot(d, along) < 0 ? -1 : 1;

        for (let a = 0; a < 3; a++) along[a] += d[a] * sign;
    }

    // the way into the opening, which a bone does not give way along
    const into: V3 = [along[1] * across[2] - along[2] * across[1], along[2] * across[0] - along[0] * across[2], along[0] * across[1] - along[1] * across[0]];
    const intoLength = Math.sqrt(dot(into, into));

    // the middle of the opening and how far apart its sides are, for which side a bone not in a row is on
    const middle: V3 = [0, 0, 0];
    const gap = Math.sqrt(dot(across, across));

    if (usable.length >= 2) {
        const first = mean(usable[0]);
        const last = mean(usable[usable.length - 1]);

        for (let a = 0; a < 3; a++) middle[a] = (first[a] + last[a]) * 0.5;
    }

    return points.map((p, i): V3 => {
        const sideOfOpening = gap > 1e-12 ? wrapSide(i, p, usable, middle, across, gap) : 0;

        if (sideOfOpening !== 0) {
            const tangent = wrapTangent(i, points, usable, along);
            const k = dot(across, tangent);
            const s: V3 = [(across[0] - tangent[0] * k) * sideOfOpening, (across[1] - tangent[1] * k) * sideOfOpening, (across[2] - tangent[2] * k) * sideOfOpening];
            const sl = Math.sqrt(dot(s, s));

            if (sl > 1e-12) return [s[0] / sl, s[1] / sl, s[2] / sl];
        }

        let o: V3 = [p[0] - centre[0], p[1] - centre[1], p[2] - centre[2]];

        if (intoLength > 1e-12) {
            const k = dot(o, into) / (intoLength * intoLength);

            for (let a = 0; a < 3; a++) o[a] -= into[a] * k;
        }

        let l = Math.sqrt(dot(o, o));

        // a bone at the very middle goes across, to its own row's side
        if (l < 1e-9) {
            let side = 1;

            usable.forEach((row, r) => { if (row.includes(i)) side = r < usable.length / 2 ? 1 : -1; });
            o = [across[0] * side, across[1] * side, across[2] * side];
            l = Math.sqrt(dot(o, o));

            if (l < 1e-12) {
                o = [0, 1, 0];
                l = 1;
            }
        }

        return [o[0] / l, o[1] / l, o[2] / l];
    });
}

/**
 * How far to move {@code point} along {@code direction} for it to be {@code margin} outside every shape (the game's {@code WrapSolver.push}): walked out a step at a
 * time, each step as long as the point is inside (or short of the margin). Returns the move, or null when it is not moved. Everything is in one space (blocks)
 */
export function wrapPush(shapes: readonly Placed[], point: V3, direction: V3, margin: number, maxMove: number): V3 | null {
    if (shapes.length === 0) return null;

    let t = 0;

    for (let step = 0; step < STEPS; step++) {
        const at: V3 = [point[0] + direction[0] * t, point[1] + direction[1] * t, point[2] + direction[2] * t];
        let d = Number.MAX_VALUE;

        for (const shape of shapes) d = Math.min(d, closeDistance(shape, at));

        if (d >= margin - 1e-6) break;

        t += Math.max(margin - d, 1e-4);

        if (t >= maxMove) {
            t = maxMove;
            break;
        }
    }

    return t > 0 ? [direction[0] * t, direction[1] * t, direction[2] * t] : null;
}

/** Pulls each push in a row toward the mean of its neighbours' when that is the bigger; it never lowers a bone's own push. {@code moves} is by bone index, {@code row} the indices in order */
export function smoothRow(moves: V3[], row: readonly number[], smooth: number): void {
    if (row.length < 2 || smooth <= 0) return;

    const before = row.map(i => [...moves[i]] as V3);

    for (let i = 0; i < row.length; i++) {
        const own = before[i];
        const mean: V3 = [0, 0, 0];
        let count = 0;

        for (const j of [i - 1, i + 1]) {
            if (j < 0 || j >= row.length) continue;

            for (let a = 0; a < 3; a++) mean[a] += before[j][a];

            count++;
        }

        const ownLength = Math.hypot(own[0], own[1], own[2]);
        const meanLength = Math.hypot(mean[0], mean[1], mean[2]) / count;

        if (meanLength > ownLength) {
            for (let a = 0; a < 3; a++) moves[row[i]][a] = own[a] + (mean[a] / count - own[a]) * smooth;
        }
    }
}

/** Eases a bone's offset toward its target: at the opening rate while the target is farther out than it is, at the closing rate while it is coming back */
export function easeOffset(offset: V3, target: V3, params: WrapParams, seconds: number): void {
    const now = Math.hypot(offset[0], offset[1], offset[2]);
    const goal = Math.hypot(target[0], target[1], target[2]);
    const rate = goal > now ? params.open : params.close;
    const k = 1 - Math.exp(-rate * seconds);

    for (let a = 0; a < 3; a++) {
        offset[a] += (target[a] - offset[a]) * k;

        if (Math.abs(offset[a]) < 1e-7) offset[a] = 0;
    }
}

/**
 * The wraps of one model, one offset per armature bone, in a space of the caller's choosing (the world, blocks). The caller says where each bone is now (as the
 * animation has it) and gets the offset to add
 */
export class WrapSolver {
    private readonly offsets = new Map<string, V3>();

    constructor(private readonly wraps: ReadonlyMap<string, WrapParams>) {}

    get size(): number {
        return this.wraps.size;
    }

    /** Whether any wrap names this bone */
    names(bone: string): boolean {
        for (const params of this.wraps.values()) {
            if (wrapsBone(params, bone)) return true;
        }

        return false;
    }

    /** The offset of a bone now, a copy */
    offset(bone: string): V3 {
        const o = this.offsets.get(bone);

        return o ? [o[0], o[1], o[2]] : [0, 0, 0];
    }

    reset(): void {
        this.offsets.clear();
    }

    /**
     * One step: every wrapped bone's offset eased toward the push the shapes call for
     *
     * @param positions Where each armature bone is, as the animation has it (blocks)
     * @param shapes By layer, the shapes of the other bodies
     * @param weights A scale on each wrap's weight, by wrap name (1 when missing)
     */
    step(positions: ReadonlyMap<string, V3>, shapes: (layer: string) => readonly Placed[], seconds: number, weights?: ReadonlyMap<string, number>): void {
        const total = new Map<string, V3>();

        for (const [name, params] of this.wraps) {
            const names = [...positions.keys()].filter(b => wrapsBone(params, b));
            const index = new Map(names.map((n, i) => [n, i]));
            const present = [...new Set(params.collidesWith)].flatMap(layer => shapes(layer)).filter(s => feelsBones(params, s.bones));
            const rows = params.rows.map(row => row.filter(n => index.has(n)).map(n => index.get(n)!));
            const points = names.map(n => positions.get(n)!);
            // each bone gives way across the opening, out from the middle of the bones: a ring round what is put through it
            const outward = wrapOutward(points, rows);
            const moves: V3[] = names.map((n, i) => (present.length > 0 ? wrapPush(present, points[i], outward[i], params.margin, params.maxMove) : null) ?? [0, 0, 0]);

            for (const row of rows) smoothRow(moves, row, params.smooth);

            const weight = params.weight * (weights?.get(name) ?? 1);

            names.forEach((n, i) => {
                const sum = total.get(n) ?? [0, 0, 0];

                for (let a = 0; a < 3; a++) sum[a] += moves[i][a] * weight;

                total.set(n, sum);
            });

            for (const n of names) {
                const offset = this.offsets.get(n) ?? [0, 0, 0];

                easeOffset(offset, total.get(n)!, params, seconds);
                this.offsets.set(n, offset);
            }
        }
    }
}
