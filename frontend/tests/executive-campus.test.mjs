import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import ts from 'typescript';
const source = fs.readFileSync(new URL('../src/lib/campus-hours.ts', import.meta.url), 'utf8');
const exportsObject = {};
new Function('exports', ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText)(exportsObject);
const resolve = exportsObject.resolveExecutiveCampus;
test('Direct entry preserves default and explicit campus', () => {
  assert.equal(resolve({}, undefined), 'Valladolid');
  assert.equal(resolve({campus:'Mérida'}, undefined), 'Mérida');
});
test('Department missing campus never defaults, even with explicit campus', () => {
  for (const campus of [null, '', '  ', undefined]) {
    for (const departmentOnly of [true,false]) {
      assert.equal(resolve({department_id:'62'}, {campus}, departmentOnly), null);
      assert.equal(resolve({department_id:'62',campus:'Valladolid'}, {campus}, departmentOnly), null);
    }
  }
  assert.equal(resolve({department_id:'999'}, undefined), null);
});
test('A known department resolves its campus and the department report cannot switch it', () => {
  assert.equal(resolve({department_id:'62'}, {campus:'Mérida'}), 'Mérida');
  assert.equal(resolve({department_id:'62', campus:'Valladolid'}, {campus:'Mérida'},true), 'Mérida');
});
