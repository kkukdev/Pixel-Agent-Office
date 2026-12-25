/** Vite의 파서로 프론트엔드 정적 import·재노출의 계층 위반과 순환 검증 */

import { readFileSync, readdirSync } from 'node:fs'
import { dirname, extname, join, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parseSync } from 'vite'

const sourceRoot = fileURLToPath(new URL('../src/', import.meta.url))
const extensions = ['.ts', '.tsx', '.js', '.jsx', '.mts', '.cts', '.mjs', '.cjs']

/** 상대 경로 및 Vite의 /src 경로에 대응하는 소스 모듈 해석 */
function resolveSource(file, specifier, files) {
    let target
    if (specifier.startsWith('.')) {
        target = resolve(dirname(file), specifier)
    } else if (specifier.startsWith('/src/')) {
        target = join(sourceRoot, specifier.slice('/src/'.length))
    } else {
        return
    }

    const basename = target.replace(/\.(?:mjs|cjs|jsx|js)$/, '')
    return [
        target,
        ...extensions.map(extension => basename + extension),
        ...extensions.map(extension => join(target, 'index' + extension)),
    ].find(candidate => files.has(candidate))
}

/** 저장소 내 소스 경로를 플랫폼에 관계없이 같은 형태로 표시 */
function sourcePath(file) {
    return relative(sourceRoot, file).split(sep).join('/')
}

/** 공통 코드·엔진의 역참조와 앱 셸의 기능 내부 파일 직접 접근 검사 */
function boundaryViolation(source, destination, specifier) {
    const referencesApp = destination?.startsWith('app/') || ['App.tsx', 'main.tsx'].includes(destination)
    const referencesFeature = destination?.startsWith('features/')
    if (source.startsWith('shared/') && (referencesApp || referencesFeature)) {
        return '공통 코드의 앱·기능 참조'
    }
    if (source.startsWith('engine/')) {
        const referencesReact = /^(?:react|react-dom)(?:\/|$)/.test(specifier)
        const referencesReactOrHttp = /^shared\/(?:api|ui)\//.test(destination ?? '')
        if (referencesApp || referencesFeature || referencesReact || referencesReactOrHttp) {
            return '엔진의 화면·React·HTTP 의존'
        }
    }
    if ((source === 'App.tsx' || source.startsWith('app/')) && referencesFeature && !destination.endsWith('/index.ts')) {
        return '앱 셸의 기능 공개 진입점 미사용'
    }
}

/** 현재 탐색 경로를 다시 방문할 때 발견한 첫 순환을 반환 */
function findCycle(graph) {
    const visited = new Set()
    const path = []

    /** 한 소스 파일에서 이어지는 의존 경로 탐색 */
    function visit(file) {
        const index = path.indexOf(file)
        if (index !== -1) {
            return [...path.slice(index), file]
        }
        if (visited.has(file)) {
            return
        }
        path.push(file)
        for (const dependency of graph.get(file)) {
            const cycle = visit(dependency)
            if (cycle) {
                return cycle
            }
        }
        path.pop()
        visited.add(file)
    }

    for (const file of graph.keys()) {
        const cycle = visit(file)
        if (cycle) {
            return cycle
        }
    }
}

const files = new Set(
    readdirSync(sourceRoot, { recursive: true, withFileTypes: true })
        .filter(entry => entry.isFile() && extensions.includes(extname(entry.name)))
        .map(entry => join(entry.parentPath, entry.name))
        .sort(),
)
if (files.size === 0) {
    throw new Error('frontend/src에서 검사할 소스를 찾을 수 없습니다.')
}

const graph = new Map()
const violations = []
for (const file of files) {
    const source = readFileSync(file, 'utf8')
    const path = sourcePath(file)
    const parsed = parseSync(path, source)
    if (parsed.errors.length > 0) {
        violations.push(...parsed.errors.map(error => path + ': ' + error.message))
    }
    const dependencies = new Set()
    graph.set(path, dependencies)
    for (const declaration of parsed.program.body) {
        if (!['ImportDeclaration', 'ExportNamedDeclaration', 'ExportAllDeclaration'].includes(declaration.type) ||
            !declaration.source) {
            continue
        }
        const specifier = declaration.source.value
        const target = resolveSource(file, specifier, files)
        const destination = target && sourcePath(target)
        if (destination) {
            dependencies.add(destination)
        }
        const violation = boundaryViolation(path, destination, specifier)
        if (violation) {
            const line = source.slice(0, declaration.start).split('\n').length
            violations.push(path + ':' + line + ': ' + violation + ' (' + specifier + ')')
        }
    }
}
const cycle = findCycle(graph)
if (cycle) {
    violations.push('순환 import: ' + cycle.join(' -> '))
}
if (violations.length > 0) {
    console.error(violations.join('\n'))
    process.exitCode = 1
} else {
    console.log('프론트엔드 모듈 경계 검사 통과 (' + graph.size + '개 모듈)')
}
