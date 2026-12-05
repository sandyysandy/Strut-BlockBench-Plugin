import {createHash} from 'crypto';
import {
    findBlender, idleInstance, installArguments, isFresh, newestFirst, openExpression, planEdit, sessionId, writtenByBlender,
} from '../ts/blender/bridgeLogic';

const sha1 = (text: string) => createHash('sha1').update(text, 'utf8').digest('hex');

describe('the bridge to Blender', () => {
    test("a model's session file is named as the add-on names it (Python's normcase of the absolute path, hashed)", () => {
        // hashlib.sha1(os.path.normcase(r'C:\Models\Robot.bbmodel').encode()).hexdigest()[:16] in Python on Windows
        expect(sessionId('C:\\Models\\Robot.bbmodel', 'win32', sha1)).toBe(sha1('c:\\models\\robot.bbmodel').slice(0, 16));
        expect(sessionId('C:/Models/Robot.bbmodel', 'win32', sha1)).toBe(sessionId('c:\\models\\ROBOT.bbmodel', 'win32', sha1));
        // elsewhere the path is taken as it is: case matters
        expect(sessionId('/home/a/Robot.bbmodel', 'posix', sha1)).not.toBe(sessionId('/home/a/robot.bbmodel', 'posix', sha1));
    });

    test('a status file is believed only while Blender keeps writing it', () => {
        expect(isFresh({time: 100}, 103)).toBe(true);
        expect(isFresh({time: 100}, 120)).toBe(false);
        expect(isFresh(null, 100)).toBe(false);
        expect(isFresh({}, 100)).toBe(false);
    });

    test('Edit in Blender: saves when Blender has the model, hands it to a running Blender, else starts one', () => {
        const session = {path: 'm', pid: 1, time: 100};

        expect(planEdit(session, [], 101)).toBe('save');
        expect(planEdit({...session, time: 50}, [{pid: 2, time: 100}], 101)).toBe('hand-over');
        expect(planEdit(null, [{pid: 2, time: 10}], 101)).toBe('launch');
        expect(planEdit(null, [], 101)).toBe('launch');
    });

    test('Edit in Blender on a second model starts a Blender of its own: a Blender with a model open is not handed another', () => {
        const other = {path: 'a', pid: 2, time: 100};
        const blenders = [{pid: 2, time: 100}, {pid: 3, time: 100}];

        expect(planEdit(null, [{pid: 2, time: 100}], 101, [other])).toBe('launch');
        expect(planEdit(null, blenders, 101, [other])).toBe('hand-over');
        expect(idleInstance(blenders, [other], 101)?.pid).toBe(3);
        // a model closed long ago (its session file stale) does not keep its Blender busy
        expect(idleInstance(blenders, [{...other, time: 10}], 101)?.pid).toBe(2);
        expect(idleInstance([{pid: 2, time: 100}], [other], 101)).toBeNull();
    });

    test("only Blender's own writes make Blockbench read the file again", () => {
        expect(writtenByBlender({path: 'm', pid: 1, time: 1, sent_mtime: 1700000000.1234}, 1700000000123.4)).toBe(true);
        expect(writtenByBlender({path: 'm', pid: 1, time: 1, sent_mtime: 1700000000.1234}, 1700000005000)).toBe(false);
        expect(writtenByBlender({path: 'm', pid: 1, time: 1, sent_mtime: null}, 1700000000123)).toBe(false);
        expect(writtenByBlender(null, 1)).toBe(false);
    });

    test('the Python handed to Blender carries the path safely, quotes and backslashes and all', () => {
        const expression = openExpression('C:\\a "quoted" folder\\mödel.bbmodel');

        expect(expression).toContain('bpy.ops.strut.open_linked(filepath="C:\\\\a \\"quoted\\" folder\\\\mödel.bbmodel")');
        expect(expression.split('\n')[0]).toBe('import bpy');
    });

    test("Blender installs the add-on from its own command line and turns it on", () => {
        expect(installArguments('C:\\t\\strut_bridge.zip')).toEqual(['--factory-startup', '--command', 'extension', 'install-file', '-r', 'user_default', '-e',
            'C:\\t\\strut_bridge.zip']);
    });

    test('of several installed versions of Blender the newest is taken', () => {
        expect(newestFirst(['Blender 4.2', 'Blender 5.2', 'Blender 4.10', 'Blender 5.0'])).toEqual(['Blender 5.2', 'Blender 5.0', 'Blender 4.10',
            'Blender 4.2']);

        const files = new Set(['C:\\Program Files\\Blender Foundation', 'C:\\Program Files\\Blender Foundation\\Blender 4.2\\blender.exe',
            'C:\\Program Files\\Blender Foundation\\Blender 5.2\\blender.exe']);
        const disk = {
            exists: (p: string) => files.has(p),
            list: () => ['Blender 4.2', 'Blender 5.2', 'readme.txt'],
        };

        expect(findBlender('win32', {ProgramFiles: 'C:\\Program Files'}, disk)).toBe('C:\\Program Files\\Blender Foundation\\Blender 5.2\\blender.exe');
        expect(findBlender('darwin', {}, {exists: p => p === '/Applications/Blender.app/Contents/MacOS/Blender', list: () => []}))
            .toBe('/Applications/Blender.app/Contents/MacOS/Blender');
        expect(findBlender('linux', {PATH: '/opt/x:/opt/blender'}, {exists: p => p === '/opt/blender/blender', list: () => []})).toBe('/opt/blender/blender');
        expect(findBlender('win32', {}, {exists: () => false, list: () => []})).toBeNull();
    });
});
