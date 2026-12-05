/**
 * The Blockbench side of the bridge to Blender (the Strut Bridge add-on), as plain logic with no Blockbench or Node in it, so it is tested on
 * its own: where the bridge's status files are, what they say, where Blender is installed, and what to do when "Edit in Blender" is clicked.
 *
 * The add-on (strut_blender/strut_bridge/link.py) writes, in the system temp folder:
 *   strut_bridge/sessions/<id>.json   for each model open in a Blender: {path, pid, time, unsent, sent_mtime}
 *   strut_bridge/instances/<pid>.json for each running Blender with the add-on: {pid, time}
 * and reads strut_bridge/requests/*.json: {action: 'open', path, time, pid}, the Blender with that pid opening the model (a request with no
 * pid, from an older plugin, is taken by the first Blender with no model open)
 *
 * Each model gets a Blender of its own: a model is handed only to a Blender that has no model open, and otherwise a new Blender is started
 */

/** How long a status file is believed after it was last written (Blender writes them every two seconds) */
export const FRESH_SECONDS = 8;

export interface Session {
    path: string;
    pid: number;
    time: number;
    unsent?: boolean;
    sent_mtime?: number | null;
}

export interface Instance {
    pid: number;
    time: number;
}

export type PathStyle = 'win32' | 'posix';

/**
 * The name of a model's session file: the first 16 hex digits of the SHA-1 of its path as Python's os.path.normcase(os.path.abspath(path))
 * gives it (on Windows: lower case, backslashes), exactly as the add-on names it
 *
 * @param resolved The path made absolute and normalised (Node's path.resolve)
 */
export function sessionId(resolved: string, style: PathStyle, sha1Hex: (text: string) => string): string {
    const normal = style === 'win32' ? resolved.replace(/\//g, '\\').toLowerCase() : resolved;

    return sha1Hex(normal).slice(0, 16);
}

export function isFresh(stamp: {time?: number} | null | undefined, nowSeconds: number): boolean {
    return !!stamp && typeof stamp.time === 'number' && nowSeconds - stamp.time < FRESH_SECONDS && stamp.time - nowSeconds < FRESH_SECONDS;
}

export type EditPlan =
    /** Blender has the model open: saving is all it takes, Blender reads the save */
    | 'save'
    /** A Blender with the add-on is running with no model open: it is handed the model to open */
    | 'hand-over'
    /** Every Blender with the add-on running has a model open (or none is running): one is started on the model */
    | 'launch';

/**
 * A running Blender with the add-on and no model open, to hand a model to: one with a model open keeps to that model
 *
 * @param sessions Every session file (the models open in Blenders)
 */
export function idleInstance(instances: Instance[], sessions: Session[], nowSeconds: number): Instance | null {
    const busy = new Set(sessions.filter(s => isFresh(s, nowSeconds)).map(s => s.pid));

    return instances.find(i => isFresh(i, nowSeconds) && !busy.has(i.pid)) ?? null;
}

export function planEdit(session: Session | null, instances: Instance[], nowSeconds: number, sessions: Session[] = []): EditPlan {
    if (isFresh(session, nowSeconds))
        return 'save';

    if (idleInstance(instances, sessions, nowSeconds))
        return 'hand-over';

    return 'launch';
}

/**
 * Whether a change of the model's file was Blender writing it: the add-on says the file's time right after its last write, and only then is
 * Blockbench to read the file again (its own saves change the time too)
 *
 * @param mtimeMs The file's modification time now, as Node gives it (milliseconds)
 */
export function writtenByBlender(session: Session | null, mtimeMs: number): boolean {
    const sent = session?.sent_mtime;

    return typeof sent === 'number' && Math.abs(sent * 1000 - mtimeMs) < 5;
}

/** The Python Blender runs to open the model through the add-on, or to say plainly in its console that the add-on is missing */
export function openExpression(modelPath: string): string {
    // a JSON string is also a valid Python string literal (the same escapes, \uXXXX included)
    const path = JSON.stringify(modelPath);

    return [
        'import bpy',
        'try:',
        `    bpy.ops.strut.open_linked(filepath=${path})`,
        'except AttributeError:',
        '    print("Strut Bridge: the add-on is not enabled in this Blender (Edit > Preferences > Add-ons)")',
    ].join('\n');
}

/** Blender's own command line that installs (or updates) the add-on from a zip and turns it on */
export function installArguments(zipPath: string): string[] {
    return ['--factory-startup', '--command', 'extension', 'install-file', '-r', 'user_default', '-e', zipPath];
}

/**
 * Version numbers in folder names ("Blender 4.2", "Blender 5.2") compared as numbers, newest first
 */
export function newestFirst(names: string[]): string[] {
    const version = (name: string) => (name.match(/\d+(\.\d+)*/)?.[0] ?? '0').split('.').map(Number);

    return [...names].sort((a, b) => {
        const va = version(a);
        const vb = version(b);

        for (let i = 0; i < Math.max(va.length, vb.length); i++) {
            const d = (vb[i] ?? 0) - (va[i] ?? 0);

            if (d !== 0)
                return d;
        }

        return a.localeCompare(b);
    });
}

export interface Disk {
    exists(path: string): boolean;
    list(dir: string): string[];
}

/** Where Blender usually is, newest first, of those that exist: the official installers', Steam's, the Mac app, Linux's usual places */
export function findBlender(platform: string, env: Record<string, string | undefined>, disk: Disk): string | null {
    const candidates: string[] = [];

    if (platform === 'win32') {
        for (const root of [env['ProgramFiles'], env['ProgramW6432'], 'C:\\Program Files'].filter(Boolean) as string[]) {
            const foundation = `${root}\\Blender Foundation`;

            if (disk.exists(foundation))
                for (const name of newestFirst(disk.list(foundation).filter(n => /^Blender/i.test(n))))
                    candidates.push(`${foundation}\\${name}\\blender.exe`);
        }

        for (const steam of [env['ProgramFiles(x86)'], 'C:\\Program Files (x86)'].filter(Boolean) as string[])
            candidates.push(`${steam}\\Steam\\steamapps\\common\\Blender\\blender.exe`);

        if (env['LOCALAPPDATA']) {
            const store = `${env['LOCALAPPDATA']}\\Microsoft\\WindowsApps`;
            candidates.push(`${store}\\blender.exe`);
        }
    }
    else if (platform === 'darwin') {
        candidates.push('/Applications/Blender.app/Contents/MacOS/Blender');

        if (env['HOME'])
            candidates.push(`${env['HOME']}/Applications/Blender.app/Contents/MacOS/Blender`);
    }
    else {
        candidates.push('/usr/bin/blender', '/usr/local/bin/blender', '/snap/bin/blender', '/var/lib/flatpak/exports/bin/org.blender.Blender');

        for (const dir of (env['PATH'] ?? '').split(':').filter(Boolean))
            candidates.push(`${dir}/blender`);
    }

    return candidates.find(c => disk.exists(c)) ?? null;
}
