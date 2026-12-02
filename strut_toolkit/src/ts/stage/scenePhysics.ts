/* eslint-disable @typescript-eslint/no-explicit-any */
import { STRUT_WORKSPACE_ID } from '../constants';
import { ActorSimulation } from '../physicsTab';
import { offeredBedShapes } from './bedShapes';
import { Placed } from '../physics/solvers';
import { checkPhysics } from '../physics/config';
import { actorGroups, readMeta, writeMeta } from './stageProject';

/**
 * Previewing a scene with its characters' physics: while the scene's animation is shown, every character that has physics is simulated on top of it, so a clip can be
 * judged with the hair, tails and flesh moving the way the game will move them
 * <p>
 * It is a view and nothing else. The physics is the one the character's own model carries (read when the model was loaded), simulated bone by bone on the character's
 * own bones; no bone, key, setting or file of the scene is changed, and nothing about it is exported. Turning it off, or a character's physics off, puts the bones back
 * as the animation has them. What a character's physics collides with is the floor and, when the Pack Creator's link has the game's bed shown, the bed
 */

const G = globalThis as any;
/** Shown with the preview's status, so it can be told which build is running */
const BUILD = 'preview build 5';

let preview = false;
const simulations = new Map<string, { group: any; sim: ActorSimulation }>();
let listening = false;
let status = '';

/** What the preview collides with, as the last frame saw it, for the panel */
export function physicsStatus(): string {
    return preview ? status : '';
}

/** Whether the preview is on */
export function physicsPreviewOn(): boolean {
    return preview;
}

function inScene(): boolean {
    return G.Format?.id === STRUT_WORKSPACE_ID;
}

function clear(): void {
    if (settle) clearTimeout(settle);

    settle = null;
    for (const { sim } of simulations.values()) sim.dispose();

    simulations.clear();
    lastBodies.clear();
    lastSeconds = null;
}

/**
 * The physics document of a character that is only a body in the preview (its own physics is off, or it has none): no springs, chains, cloth or flesh, only its colliders, which
 * are made from its model when it has none of its own, so the other characters' soft parts have something to press on
 */
function collidersOnly(text: string | undefined): string {
    let document: Record<string, any> = {};

    try {
        const parsed = text ? JSON.parse(text) : {};

        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) document = parsed;
    }
    catch { /* a config that is not JSON is only a body */ }

    const { bones, chains, cloth, flesh, ...kept } = document;

    void bones; void chains; void cloth; void flesh;

    return JSON.stringify({ ...kept, autoColliders: kept.autoColliders ?? true });
}

/** The characters of the preview: every one is a body, hidden or not, and the ones with physics on are simulated */
function wanted(): { role: string; group: any; text: string }[] {
    const meta = readMeta();

    if (!meta) return [];

    const out: { role: string; group: any; text: string }[] = [];

    for (const [role, group] of actorGroups()) {
        const data = meta.actors[role];

        // a hidden character is still a body and still simulated: hiding takes it out of sight, nothing else (its soft parts are not drawn, see shownInEditor)
        if (!data) continue;

        out.push({ role, group, text: data.physics && data.physicsOn !== false ? data.physics : collidersOnly(data.physics) });
    }

    return out;
}

/** Every character's body shapes as of the last step, so each one's soft parts press on the others' (a frame behind, whoever is stepped first) */
const lastBodies = new Map<string, Placed[]>();
/** The animation time the last frame was shown at, to tell a jump (a scrub) from a step */
let lastSeconds: number | null = null;
/** Whether the frames being shown are the run-up to a time that was jumped to */
let rolling = false;
/** How far back from a time jumped to the physics is run up from, and how finely: it settles in that long, and the same time always shows the same pose */
const RUN_UP = 0.6;
const RUN_UP_STEP = 1 / 15;
/** How long the time must stay still before the run-up is made, so dragging along the timeline is not slowed by one for every move */
const SETTLE_MS = 300;
let settle: ReturnType<typeof setTimeout> | null = null;
/** A step forward of more than this is a jump too */
const JUMP = 1;

/** Steps every character's physics to {@code seconds} of the animation, which has just been shown */
function stepAll(seconds: number, draw = true): void {
    const list = wanted();
    const live = new Set(list.map(entry => entry.role));

    for (const [role, held] of [...simulations]) {
        if (!live.has(role)) {
            held.sim.dispose();
            simulations.delete(role);
            lastBodies.delete(role);
        }
    }

    const shapes = offeredBedShapes();
    const notes = ['floor', shapes.length > 0 ? `the bed (${shapes.length} shapes)` : 'no bed shown by the Pack Creator link'];

    for (const { role, group, text } of list) {
        let held = simulations.get(role);

        // another model, or the same actor put somewhere else: a new rig
        if (held && (held.group !== group || held.sim.text !== text)) {
            held.sim.dispose();
            held = undefined;
        }

        if (!held) {
            held = { group, sim: new ActorSimulation(group, text) };
            simulations.set(role, held);
        }

        const others = [...lastBodies].filter(([other]) => other !== role).flatMap(([, bodies]) => bodies);

        held.sim.step(seconds, shapes, others, draw);
        lastBodies.set(role, held.sim.bodies());
    }

    const moving = [...simulations.values()].flatMap(({ sim }) => [...sim.shifts()]).filter(([, far]) => far > 0).sort((a, b) => b[1] - a[1]).slice(0, 6);

    status = `[${BUILD}] ${moving.length > 0 ? `Moving: ${moving.map(([name, far]) => `${name} ${far.toFixed(3)}`).join(', ')} (blocks). ` : 'Nothing is moving yet. '}Collides with: ${notes.join(', ')}${list.length > 1 ? `, and the bodies of the other ${list.length - 1} character${list.length > 2 ? 's' : ''}` : ''}`;
}

/**
 * Shows the same pose a scrub to {@code seconds} would show if the animation had been played up to it: the physics is run from a little before, a frame at a time, through the
 * animation (each frame is shown, so every bone is where the animation has it), and then the time asked for is shown again
 */
function runUpTo(seconds: number): void {
    const timeline = G.Timeline;

    if (!timeline?.setTime || !G.Animator?.preview) {
        stepAll(seconds);

        return;
    }

    rolling = true;

    try {
        for (const { sim } of simulations.values()) sim.reset();

        for (let t = Math.max(0, seconds - RUN_UP); t < seconds - 1e-6; t += RUN_UP_STEP) {
            timeline.setTime(t);
            G.Animator.preview();
        }
    }
    finally {
        rolling = false;
    }

    timeline.setTime(seconds);
    G.Animator.preview();
}

/** Shows the scene's pose with the physics on it: called after Blockbench has shown a frame of the animation */
function onFrame(): void {
    if (!preview || !inScene()) return;

    try {
        const seconds = Number(G.Timeline?.time) || 0;

        // a frame of a run-up is stepped as it comes
        if (rolling) {
            stepAll(seconds, false);

            return;
        }

        const before = lastSeconds;

        lastSeconds = seconds;

        // time went back, or a long way forward: the physics of the time before it is not the physics of this one, so it is made again. Playing past the end back to the start is
        // not a scrub, and a time at the very start has nothing before it to run up from
        if (before !== null && (seconds < before - 0.02 || seconds - before > JUMP) && seconds > 0.05) {
            // dragging along the timeline is a jump at every move: the animation's own pose is shown meanwhile, and the physics is made once the time has stayed still
            for (const { sim } of simulations.values()) sim.suspend();

            if (settle) clearTimeout(settle);

            settle = setTimeout(() => {
                settle = null;

                try {
                    if (preview && inScene()) runUpTo(Number(G.Timeline?.time) || 0);
                }
                catch (error) {
                    stopped(error);
                }
            }, SETTLE_MS);

            return;
        }

        if (settle) {
            clearTimeout(settle);
            settle = null;
        }

        stepAll(seconds);

        for (const p of (G.Preview?.all ?? []) as any[]) p.render?.();
    }
    catch (error) {
        stopped(error);
    }
}

/** The preview could not go on: it is switched off, and says why */
function stopped(error: unknown): void {
    preview = false;
    rolling = false;
    clear();
    (Blockbench as any).showQuickMessage?.(`The physics preview stopped: ${(error as Error).message}`, 4000);
}

/** Turns the preview on or off, and shows the scene's pose again at once */
export function setPhysicsPreview(on: boolean): void {
    if (on === preview) return;

    preview = on;

    if (!on) clear();

    try {
        G.Animator?.preview?.();
    }
    catch { /* nothing is shown yet */ }
}

function boneNamesUnder(group: any): string[] {
    const names: string[] = [];
    const visit = (node: any): void => {
        for (const child of node.children ?? []) {
            if (child && typeof child.name === 'string' && Array.isArray(child.children)) {
                names.push(child.name);
                visit(child);
            }
        }
    };

    visit(group);

    return names;
}

/**
 * Attaches a physics config to a role of the scene, for the preview: the same JSON the game reads for the character (bones, chains, flesh, colliders), which says which bone
 * does what. It is kept in the project and in nothing that is exported
 *
 * @returns what is wrong with it (empty when it is fine); an unusable file is not attached
 */
export function attachActorPhysics(role: string, fileName: string, text: string): { attached: boolean; notes: string[] } {
    const meta = readMeta();
    const data = meta?.actors[role];
    const group = actorGroups().get(role);

    if (!meta || !data || !group) return { attached: false, notes: [`there is no character "${role}"`] };

    const check = checkPhysics(text, boneNamesUnder(group));

    if (check.document === null) return { attached: false, notes: [...check.warnings] };

    data.physics = text;
    data.physicsFile = fileName;
    data.physicsOn = true;
    writeMeta(meta);
    simulations.get(role)?.sim.dispose();
    simulations.delete(role);

    return { attached: true, notes: [...check.warnings] };
}

/** Takes the attached physics config off a role */
export function detachActorPhysics(role: string): void {
    const meta = readMeta();
    const data = meta?.actors[role];

    if (!meta || !data) return;

    delete data.physics;
    delete data.physicsFile;
    writeMeta(meta);
    simulations.get(role)?.sim.dispose();
    simulations.delete(role);

    try {
        G.Animator?.preview?.();
    }
    catch { /* nothing is shown yet */ }
}

/** Switches one character's physics in the preview on or off (a setting of the project only) */
export function setActorPhysics(role: string, on: boolean): void {
    const meta = readMeta();
    const data = meta?.actors[role];

    if (!meta || !data) return;

    data.physicsOn = on;
    writeMeta(meta);

    if (!on) {
        simulations.get(role)?.sim.dispose();
        simulations.delete(role);

        try {
            G.Animator?.preview?.();
        }
        catch { /* nothing is shown yet */ }
    }
}

function onProjectChange(): void {
    preview = false;
    clear();
}

export function loadScenePhysics(): void {
    if (listening) return;

    listening = true;
    Blockbench.on('display_animation_frame', onFrame);
    Blockbench.on('select_project', onProjectChange);
    Blockbench.on('unselect_project', onProjectChange);
}

export function unloadScenePhysics(): void {
    if (!listening) return;

    listening = false;
    Blockbench.removeListener('display_animation_frame', onFrame);
    Blockbench.removeListener('select_project', onProjectChange);
    Blockbench.removeListener('unselect_project', onProjectChange);
    preview = false;
    clear();
}
