/* eslint-disable @typescript-eslint/no-explicit-any */
import {BLENDER_ADDON_VERSION, BLENDER_ADDON_ZIP} from './addonZip';
import {
    findBlender, idleInstance, installArguments, Instance, isFresh, openExpression, planEdit, Session, sessionId, writtenByBlender,
} from './bridgeLogic';

/**
 * "Edit in Blender": the model goes to Blender (the Strut Bridge add-on, which this plugin carries and installs), and Blender's sends come back
 * by themselves. Nothing here runs, and nothing asks for permission, until the action is used: Blender is optional
 */

const SETTING_BLENDER_PATH = 'strut_blender_path';
const SETTING_BLENDER_AUTO_RELOAD = 'strut_blender_auto_reload';
const INSTALLED_KEY = 'strut_blender_addon_installed';

const G = globalThis as any;

/** How often a linked model's file is looked at (ms) */
const POLL = 1000;

interface Watch {
    path: string;
    timer: any;
    mtime: number;
    /** A send of Blender's arrived while the project was not the one in front */
    pending: boolean;
    asking: boolean;
}

const watches = new Map<string, Watch>();
let settings: any[] = [];
let actions: any[] = [];
let onSelectProject: ((...args: any[]) => void) | null = null;

// ---------------------------------------------------------------------------------------------------------------------------------------------
// Native access, asked for once, with the reason
// ---------------------------------------------------------------------------------------------------------------------------------------------

/**
 * Blockbench's gate to Node's modules. It is no global: Blockbench hands it to the plugin's code as a parameter (the code runs inside
 * {@code new Function('requireNativeModule', 'require', code)}), so it is reached by its bare name; a test may put one on globalThis instead
 */
function native(name: string, options?: any): any {
    const gate = typeof requireNativeModule === 'function' ? requireNativeModule : G.requireNativeModule;

    if (typeof gate !== 'function')
        throw new Error('Blockbench gives this plugin no access to native modules (requireNativeModule is missing)');

    return (gate as any)(name, options);
}

function nativeFs(ask = true): any {
    return native('fs', {
        message: 'To hand the model to Blender and see when Blender sends it back, Strut Toolkit reads and writes the model file and small status files in your temp folder.',
        optional: true,
        show_permission_dialog: ask,
    });
}

function nativeChild(): any {
    return native('child_process', {message: 'To start Blender with your model, and to install the Strut Bridge add-on into it.', optional: true});
}

const pathModule = (): any => native('path');
const cryptoModule = (): any => native('crypto');

/** Says why Edit in Blender stopped, rather than doing nothing */
function failed(why: string): void {
    console.error('Strut Toolkit, Edit in Blender:', why);
    Blockbench.showMessageBox({title: 'Edit in Blender', message: why} as any);
}

function platform(): string {
    return G.SystemInfo?.platform ?? G.process?.platform ?? 'win32';
}

function bridgeDir(): string {
    return pathModule().join(G.SystemInfo?.temp_directory ?? '', 'strut_bridge');
}

function readJson<T>(fs: any, file: string): T | null {
    try {
        return fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf-8')) as T : null;
    }
    catch {
        return null;
    }
}

function sessionFile(modelPath: string): string {
    const path = pathModule();
    const style = platform() === 'win32' ? 'win32' : 'posix';
    const id = sessionId(path.resolve(modelPath), style, text => cryptoModule().createHash('sha1').update(text, 'utf8').digest('hex'));

    return path.join(bridgeDir(), 'sessions', `${id}.json`);
}

function readSession(fs: any, modelPath: string): Session | null {
    return readJson<Session>(fs, sessionFile(modelPath));
}

function readInstances(fs: any): Instance[] {
    const dir = pathModule().join(bridgeDir(), 'instances');

    try {
        return fs.existsSync(dir) ? fs.readdirSync(dir).filter((n: string) => n.endsWith('.json')).map((n: string) => readJson<Instance>(fs, pathModule().join(dir, n)))
            .filter(Boolean) as Instance[] : [];
    }
    catch {
        return [];
    }
}

function readSessions(fs: any): Session[] {
    const dir = pathModule().join(bridgeDir(), 'sessions');

    try {
        return fs.existsSync(dir) ? fs.readdirSync(dir).filter((n: string) => n.endsWith('.json')).map((n: string) => readJson<Session>(fs, pathModule().join(dir, n)))
            .filter(Boolean) as Session[] : [];
    }
    catch {
        return [];
    }
}

const now = () => Date.now() / 1000;
const sleep = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));

// ---------------------------------------------------------------------------------------------------------------------------------------------
// Blender itself
// ---------------------------------------------------------------------------------------------------------------------------------------------

function blenderPath(fs: any): string | null {
    const chosen = String(G.settings?.[SETTING_BLENDER_PATH]?.value ?? '').trim();

    if (chosen)
        return fs.existsSync(chosen) ? chosen : null;

    const env = G.process?.env ?? {};

    return findBlender(platform(), {...env, HOME: G.SystemInfo?.home_directory ?? env.HOME}, {
        exists: (p: string) => {
            try {
                return fs.existsSync(p);
            }
            catch {
                return false;
            }
        },
        list: (dir: string) => {
            try {
                return fs.readdirSync(dir);
            }
            catch {
                return [];
            }
        },
    });
}

/** Asks where Blender is when it was not found, and remembers it */
function chooseBlender(): Promise<string | null> {
    return new Promise(resolve => {
        Blockbench.showMessageBox({
            title: 'Where is Blender?',
            message: 'Blender was not found where it is usually installed. Point to blender.exe (on a Mac, Blender.app/Contents/MacOS/Blender), or install Blender from blender.org first.',
            buttons: ['Choose Blender…', 'Cancel'],
            confirm: 0,
            cancel: 1,
        } as any, (button: any) => {
            if (button !== 0)
                return resolve(null);

            Blockbench.import({
                resource_id: 'strut_blender',
                extensions: platform() === 'win32' ? ['exe'] : [],
                type: 'Blender',
                readtype: 'none' as any,
            } as any, (files: any[]) => {
                const chosen = files?.[0]?.path ?? null;

                if (chosen && G.settings?.[SETTING_BLENDER_PATH])
                    G.settings[SETTING_BLENDER_PATH].set(chosen);

                resolve(chosen);
            });
        });
    });
}

function run(child: any, exe: string, args: string[]): Promise<number> {
    return new Promise(resolve => {
        try {
            const process = child.spawn(exe, args, {stdio: 'ignore', windowsHide: true});
            process.on('exit', (code: number) => resolve(code ?? 1));
            process.on('error', () => resolve(1));
        }
        catch {
            resolve(1);
        }
    });
}

/** Installs the add-on this plugin carries into Blender (or updates it), once per version */
async function ensureAddon(fs: any, child: any, blender: string, force = false): Promise<boolean> {
    if (!force && localStorage.getItem(INSTALLED_KEY) === `${BLENDER_ADDON_VERSION}|${blender}`)
        return true;

    const path = pathModule();
    const zip = path.join(bridgeDir(), `strut_bridge-${BLENDER_ADDON_VERSION}.zip`);
    fs.mkdirSync(bridgeDir(), {recursive: true});
    fs.writeFileSync(zip, G.Buffer.from(BLENDER_ADDON_ZIP, 'base64'));
    Blockbench.showStatusMessage('Installing the Strut Bridge add-on into Blender…', 4000);
    const code = await run(child, blender, installArguments(zip));

    if (code !== 0) {
        Blockbench.showMessageBox({
            title: 'Blender add-on',
            message: `Blender could not install the Strut Bridge add-on by itself (exit code ${code}). In Blender: Edit > Preferences > Get Extensions > Install from Disk, and pick:\n\n${zip}`,
        } as any);

        return false;
    }

    localStorage.setItem(INSTALLED_KEY, `${BLENDER_ADDON_VERSION}|${blender}`);

    return true;
}

// ---------------------------------------------------------------------------------------------------------------------------------------------
// Edit in Blender
// ---------------------------------------------------------------------------------------------------------------------------------------------

function saveProject(): boolean {
    if (!Project)
        return false;

    if (!Project.save_path || !/\.bbmodel$/i.test(Project.save_path)) {
        Blockbench.showMessageBox({
            title: 'Edit in Blender',
            message: 'Save the project as a .bbmodel first (File > Save Project As); Blender works on that file.',
        } as any);

        return false;
    }

    if (!Project.saved)
        (BarItems.save_project as any).trigger();

    return true;
}

async function waitForSession(fs: any, modelPath: string, seconds: number): Promise<boolean> {
    for (let i = 0; i < seconds * 2; i++) {
        if (isFresh(readSession(fs, modelPath), now()))
            return true;

        await sleep(500);
    }

    return false;
}

export async function editInBlender(): Promise<void> {
    if (!isApp) {
        Blockbench.showMessageBox({title: 'Edit in Blender', message: 'Editing in Blender needs the Blockbench desktop app.'} as any);
        return;
    }

    if (!saveProject())
        return;

    const fs = nativeFs();

    if (!fs)
        return failed('Strut Toolkit needs to access files to hand the model to Blender, and that was denied. Use Edit in Blender again and allow it.');

    const modelPath = Project!.save_path;
    watch(Project, modelPath, fs);
    const instances = readInstances(fs);
    const sessions = readSessions(fs);
    const plan = planEdit(readSession(fs, modelPath), instances, now(), sessions);

    if (plan === 'save') {
        Blockbench.showQuickMessage('Saved: Blender has it open and reads it now', 2500);
        return;
    }

    if (plan === 'hand-over') {
        const path = pathModule();
        const dir = path.join(bridgeDir(), 'requests');
        const file = path.join(dir, `${Date.now()}-${Math.random().toString(36).slice(2, 8)}.json`);
        fs.mkdirSync(dir, {recursive: true});
        // for that Blender only: one with another model open keeps to it
        fs.writeFileSync(file, JSON.stringify({action: 'open', path: modelPath, time: now(), pid: idleInstance(instances, sessions, now())?.pid}));
        Blockbench.showQuickMessage('Opening in Blender…', 2000);

        if (await waitForSession(fs, modelPath, 6))
            return Blockbench.showQuickMessage('Opened in Blender', 2000);

        // nobody took it: start a Blender of its own
        try {
            if (fs.existsSync(file))
                fs.unlinkSync(file);
        }
        catch {
            // taken meanwhile
        }
    }

    const child = nativeChild();

    if (!child)
        return failed('Strut Toolkit needs to launch programs to start Blender, and that was denied. Use Edit in Blender again and allow it.');

    const blender = blenderPath(fs) ?? await chooseBlender();

    if (!blender)
        return;

    await ensureAddon(fs, child, blender);

    try {
        const process = child.spawn(blender, ['--python-expr', openExpression(modelPath)], {detached: true, stdio: 'ignore'});
        process.unref();
    }
    catch (e) {
        Blockbench.showMessageBox({title: 'Edit in Blender', message: `Blender could not be started: ${e}`} as any);
        return;
    }

    Blockbench.showQuickMessage('Starting Blender…', 3000);

    if (!await waitForSession(fs, modelPath, 60)) {
        Blockbench.showMessageBox({
            title: 'Edit in Blender',
            message: 'Blender started, but the Strut Bridge add-on did not answer. In Blender, check Edit > Preferences > Add-ons that "Strut Bridge" is on, or use Tools > Install Blender Add-on here and start again.',
        } as any);
    }
}

// ---------------------------------------------------------------------------------------------------------------------------------------------
// Blender's sends, read back
// ---------------------------------------------------------------------------------------------------------------------------------------------

function mtimeOf(fs: any, path: string): number {
    try {
        return fs.statSync(path).mtimeMs;
    }
    catch {
        return 0;
    }
}

/** Starts looking at a project's file for Blender's sends */
function watch(project: any, path: string, fs: any): void {
    const existing = watches.get(project.uuid);

    if (existing && existing.path === path)
        return;

    if (existing)
        clearInterval(existing.timer);

    const entry: Watch = {path, timer: null, mtime: mtimeOf(fs, path), pending: false, asking: false};
    entry.timer = setInterval(() => look(project, entry, fs), POLL);
    watches.set(project.uuid, entry);
}

function stopWatching(uuid: string): void {
    const entry = watches.get(uuid);

    if (entry) {
        clearInterval(entry.timer);
        watches.delete(uuid);
    }
}

function look(project: any, entry: Watch, fs: any): void {
    if (!G.ModelProject?.all?.includes(project))
        return stopWatching(project.uuid);

    const mtime = mtimeOf(fs, entry.path);

    if (!mtime || mtime === entry.mtime)
        return;

    // Blender says the time of its write as soon as it has written; give it a moment
    if (!writtenByBlender(readSession(fs, entry.path), mtime)) {
        if (Date.now() - mtime < 4000)
            return;

        // Blockbench's own save, or something else's
        entry.mtime = mtime;
        return;
    }

    entry.mtime = mtime;

    if (Project !== project) {
        entry.pending = true;
        return;
    }

    arrived(project, entry);
}

function arrived(project: any, entry: Watch): void {
    entry.pending = false;
    const autoReload = G.settings?.[SETTING_BLENDER_AUTO_RELOAD]?.value !== false;

    if (project.saved && autoReload) {
        reloadProject(entry.path, 'Read what Blender sent');
        return;
    }

    if (entry.asking)
        return;

    entry.asking = true;
    Blockbench.showMessageBox({
        title: 'Blender sent this model',
        message: project.saved
            ? 'Blender sent its changes. Read them in now?'
            : 'Blender sent its changes, and this project has changes not saved here. Reading Blender\'s in drops those; keeping them and saving overwrites what Blender sent.',
        buttons: ['Read Blender\'s', 'Keep this'],
        confirm: 0,
        cancel: 1,
    } as any, (button: any) => {
        entry.asking = false;

        if (button === 0)
            reloadProject(entry.path, 'Read what Blender sent');
    });
}

/** Reads the project's file again in its place, keeping the mode and the camera */
async function reloadProject(path: string, message: string): Promise<void> {
    const preview = G.Preview?.selected;
    const camera = preview?.camera ? {position: preview.camera.position.toArray(), target: preview.controls?.target?.toArray()} : null;
    const mode = G.Modes?.selected?.id;
    const old = Project as any;
    const fs = nativeFs(false);

    if (!old || !fs)
        return;

    stopWatching(old.uuid);

    if (!await old.close(true))
        return;

    Blockbench.read([path], {}, (files: any[]) => {
        G.loadModelFile(files[0], []);

        setTimeout(() => {
            if (mode && G.Modes?.options?.[mode] && G.Modes.selected?.id !== mode)
                G.Modes.options[mode].select();

            const view = G.Preview?.selected;

            if (camera && view?.camera) {
                view.camera.position.fromArray(camera.position);

                if (camera.target && view.controls?.target)
                    view.controls.target.fromArray(camera.target);

                view.controls?.update?.();
            }

            if (Project)
                watch(Project, path, fs);

            Blockbench.showQuickMessage(message, 2000);
        }, 50);
    });
}

/** A project brought forward: what Blender sent while it was behind is read; a model Blender has open is watched without asking again */
function selected(): void {
    const project = Project as any;

    if (!project)
        return;

    const entry = watches.get(project.uuid);

    if (entry?.pending)
        return arrived(project, entry);

    if (!entry && project.save_path && /\.bbmodel$/i.test(project.save_path)) {
        // only with the permission already given: nobody who does not use Blender is asked anything
        const fs = nativeFs(false);

        if (fs && isFresh(readSession(fs, project.save_path), now()))
            watch(project, project.save_path, fs);
    }
}

// ---------------------------------------------------------------------------------------------------------------------------------------------
// Registration
// ---------------------------------------------------------------------------------------------------------------------------------------------

async function installAddon(): Promise<void> {
    const fs = nativeFs();
    const child = fs && nativeChild();

    if (!fs || !child)
        return failed('Installing the add-on needs access to files and to launch Blender, and that was denied.');

    const blender = blenderPath(fs) ?? await chooseBlender();

    if (blender && await ensureAddon(fs, child, blender, true))
        Blockbench.showMessageBox({title: 'Blender add-on', message: `The Strut Bridge add-on ${BLENDER_ADDON_VERSION} is installed in Blender. Its panel is in the 3D view's sidebar (N), under Strut.`} as any);
}

export function createBlenderMenuItems(): {action: any, menuCategory: string}[] {
    actions = [
        new Action('strut_edit_in_blender', {
            name: 'Edit in Blender',
            icon: 'open_in_new',
            description: 'Save and open this model in Blender (with the Strut Bridge add-on) to work on its meshes, armature, UVs and textures. What Blender sends back is read here by itself.',
            category: 'file',
            condition: () => isApp && !!Project,
            click: () => {
                editInBlender().catch(e => failed(`Something went wrong: ${e?.message ?? e}`));
            },
        }),
        new Action('strut_install_blender_addon', {
            name: 'Install Blender Add-on',
            icon: 'extension',
            description: `Install (or update) the Strut Bridge add-on ${BLENDER_ADDON_VERSION} into Blender. Edit in Blender does this by itself the first time.`,
            category: 'file',
            condition: () => isApp,
            click: () => {
                installAddon().catch(e => failed(`Something went wrong: ${e?.message ?? e}`));
            },
        }),
    ];

    return [{action: actions[0], menuCategory: 'file'}, {action: actions[1], menuCategory: 'tools'}];
}

export function loadBlenderUi(): any[] {
    settings = [
        new Setting(SETTING_BLENDER_PATH, {
            // eslint-disable-next-line @typescript-eslint/ban-ts-comment
            // @ts-ignore: a text setting, as the plugin's other ones
            type: 'text',
            value: '',
            category: 'general',
            name: 'Blender',
            description: 'Where Blender is, for Edit in Blender (blender.exe, or Blender.app/Contents/MacOS/Blender). Leave empty to find it by itself',
        }),
        new Setting(SETTING_BLENDER_AUTO_RELOAD, {
            value: true,
            category: 'general',
            name: 'Read Blender\'s sends by themselves',
            description: 'When Blender sends a model open here with nothing unsaved, read it at once; otherwise ask',
        }),
    ];

    onSelectProject = () => selected();
    Blockbench.on('select_project', onSelectProject);

    return settings;
}

export function unloadBlenderUi(): void {
    if (onSelectProject)
        Blockbench.removeListener('select_project', onSelectProject);

    onSelectProject = null;

    for (const uuid of [...watches.keys()])
        stopWatching(uuid);

    for (const setting of settings)
        setting.delete();

    settings = [];
    actions = [];
}
