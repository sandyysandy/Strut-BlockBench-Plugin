/**
 * Bones that give way to another body and lie against it: a port of the game's {@code WrapParams} and {@code WrapSolver}, so the preview shows what the game does.
 * Each armature bone is a point; where another body's shape is at it (or nearer than {@code margin}) the bone is moved out until it rests on the surface, and a row
 * of bones carries the bigger push along so a row bends as a curve. No Blockbench globals
 */

import { matches } from './autoColliders';
import { Placed, signedDistance, V3 } from './solvers';

export const WRAP_KEYS = ['bones', 'rows', 'margin', 'reach', 'maxMove', 'smooth', 'open', 'close', 'weight', 'collidesWith'];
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
    };
}

/** Whether a bone name is one of those a wrap names (a name, or a pattern with {@code *}) */
export function wrapsBone(params: WrapParams, name: string): boolean {
    return params.bones.some(p => matches(p, name)) || params.rows.some(row => row.includes(name));
}

/**
 * How far to move {@code point} to be at least {@code margin} outside every shape: out along the way off the nearest one, by how far inside (or near) it is, as the
 * game's {@code WrapSolver.push}. Returns the move, or null when nothing is near. Everything is in one space (blocks)
 */
export function wrapPush(shapes: readonly Placed[], point: V3, margin: number, reach: number, maxMove: number): V3 | null {
    let best = Number.MAX_VALUE;
    const g: V3 = [0, 0, 0];
    const bestGradient: V3 = [0, 0, 0];

    for (const shape of shapes) {
        const d = signedDistance(shape, point, g);

        if (d < best) {
            best = d;
            bestGradient[0] = g[0];
            bestGradient[1] = g[1];
            bestGradient[2] = g[2];
        }
    }

    if (best >= margin || best > reach) return null;

    const length = Math.hypot(bestGradient[0], bestGradient[1], bestGradient[2]);

    if (length < 1e-9) return null;

    const move = Math.min(maxMove, margin - best);

    if (move <= 0) return null;

    return [bestGradient[0] / length * move, bestGradient[1] / length * move, bestGradient[2] / length * move];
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
            const present = [...new Set(params.collidesWith)].flatMap(layer => shapes(layer));
            const moves: V3[] = names.map(n => (present.length > 0 ? wrapPush(present, positions.get(n)!, params.margin, params.reach, params.maxMove) : null) ?? [0, 0, 0]);

            for (const row of params.rows) {
                smoothRow(moves, row.filter(n => index.has(n)).map(n => index.get(n)!), params.smooth);
            }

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
