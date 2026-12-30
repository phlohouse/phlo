/**
 * Discovers real endpoint methods and evaluates their production Zod parsers: those of
 * Observatory, and those in the observatory_ui/api.ts of every package that brings a page.
 */
import assert from 'node:assert/strict'
import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, relative, resolve } from 'node:path'
import { runInNewContext } from 'node:vm'
import ts from 'typescript'
import { z } from 'zod'

const require = createRequire(import.meta.url)
const apiDir = resolve(
  dirname(new URL(import.meta.url).pathname),
  '../src/lib/data/api',
)
const packages = resolve(apiDir, '../../../../../../..')
const normalize = (path) =>
  `/${path
    .replace(/^\//, '')
    .split('?')[0]
    .replace(/\{[^}]*\}/g, '{}')}`

/** What the one constant of that name is, if there is one. */
function constant(name, tree) {
  const found = []
  function find(candidate) {
    if (
      ts.isVariableDeclaration(candidate) &&
      candidate.name.getText(tree) === name.getText(tree) &&
      candidate.initializer
    )
      found.push(candidate.initializer)
    ts.forEachChild(candidate, find)
  }
  find(tree)
  if (found.length !== 1) return undefined
  const [value] = found
  return ts.isAsExpression(value) ? value.expression : value
}

function alternatives(node, tree) {
  if (ts.isStringLiteralLike(node)) return [node.text]
  if (ts.isConditionalExpression(node))
    return [
      ...alternatives(node.whenTrue, tree),
      ...alternatives(node.whenFalse, tree),
    ]
  if (ts.isIdentifier(node) && tree) {
    const value = constant(node, tree)
    if (value) return alternatives(value, tree)
  }
  // One of the words that a constant lists, such as `${posted[what]}`.
  if (ts.isElementAccessExpression(node) && tree) {
    const listed = constant(node.expression, tree)
    if (listed && ts.isObjectLiteralExpression(listed))
      return listed.properties.flatMap(({ initializer }) =>
        alternatives(initializer, tree),
      )
  }
  if (ts.isTemplateExpression(node)) {
    let paths = [node.head.text]
    for (const span of node.templateSpans) {
      let values = ['{}']
      if (
        ts.isConditionalExpression(span.expression) ||
        ts.isElementAccessExpression(span.expression)
      )
        values = alternatives(span.expression, tree)
      else if (ts.isIdentifier(span.expression)) {
        try {
          values = alternatives(span.expression, tree)
        } catch {
          /* Path parameters remain placeholders. */
        }
      }
      paths = paths.flatMap((path) =>
        values.map((value) => path + value + span.literal.text),
      )
    }
    return paths
  }
  throw new Error(`Unresolved API expression: ${node.getText()}`)
}

export function discoverContracts() {
  const cache = new Map()
  function load(filename) {
    if (cache.has(filename)) return cache.get(filename)
    const source = readFileSync(filename, 'utf8')
    const tree = ts.createSourceFile(
      filename,
      source,
      ts.ScriptTarget.Latest,
      true,
    )
    const entries = []
    function visit(node) {
      if (
        ts.isCallExpression(node) &&
        ['phloApi', 'askApi'].includes(node.expression.getText(tree)) &&
        // This one passes on what a package asks, which is looked at where it is asked.
        node.arguments[0].getText(tree) !== '`/api/v1/${path}`'
      ) {
        // What a package asks is below /api/v1/ already.
        const below =
          node.expression.getText(tree) === 'askApi' ? '/api/v1/' : ''
        const [path, schema, options] = node.arguments
        assert(path && schema, 'API call needs a response parser')
        const props =
          options && ts.isObjectLiteralExpression(options)
            ? options.properties
            : []
        const method = props.find((p) => p.name?.getText(tree) === 'method')
        const methods = method
          ? alternatives(method.initializer)
          : [
              props.some((p) => p.name?.getText(tree) === 'body')
                ? 'POST'
                : 'GET',
            ]
        const paths = alternatives(path, tree).map((found) =>
          normalize(below + found),
        )
        const text = props.some(
          (p) =>
            p.name?.getText(tree) === 'responseType' &&
            p.initializer?.getText(tree) === "'text'",
        )
        // Conditional path/method pairs use the same condition in saveQuery.
        for (const [i, route] of paths.entries()) {
          const verb = methods.length === paths.length ? methods[i] : methods[0]
          entries.push(
            `{path:${JSON.stringify(route)},method:${JSON.stringify(verb.toLowerCase())},text:${text},schema:${schema.getText(tree)}}`,
          )
        }
      }
      ts.forEachChild(node, visit)
    }
    visit(tree)
    const module = { exports: {} }
    cache.set(filename, module.exports)
    const code = ts.transpileModule(
      `${source}\nexport const __contracts = [${entries.join(',')}];`,
      {
        compilerOptions: {
          module: ts.ModuleKind.CommonJS,
          target: ts.ScriptTarget.ES2022,
        },
      },
    ).outputText
    const serverFn = () => {
      const builder = {
        inputValidator: () => builder,
        validator: () => builder,
        handler: (fn) => fn,
      }
      return builder
    }
    runInNewContext(
      code,
      {
        module,
        exports: module.exports,
        require: (name) => {
          if (name === '@tanstack/react-start')
            return { createServerFn: serverFn, createServerOnlyFn: (fn) => fn }
          if (name === '@tanstack/react-start/server')
            return { getRequestHeader: () => undefined }
          if (name === '@phlo/observatory') return {}
          if (name.startsWith('.'))
            return load(resolve(dirname(filename), `${name}.ts`))
          return require(name)
        },
      },
      { filename },
    )
    return module.exports
  }
  const own = readdirSync(apiDir)
    .filter((f) => f.endsWith('.ts') && !f.endsWith('.test.ts'))
    .map((f) => resolve(apiDir, f))
  const ofPackages = readdirSync(packages)
    .map((name) => resolve(packages, name, 'observatory_ui/api.ts'))
    .filter((file) => existsSync(file))
  return [...own, ...ofPackages].flatMap((file) =>
    load(file).__contracts.map((c) => ({
      ...c,
      file: relative(packages, file),
    })),
  )
}

function dereference(schema, document) {
  if (!schema.$ref) return schema
  return schema.$ref
    .split('/')
    .slice(1)
    .reduce((node, key) => node[key], document)
}

const saysNothing = (schema) =>
  !['type', 'anyOf', 'allOf', 'oneOf', 'enum', 'const'].some(
    (key) => key in schema,
  )

function compatible(api, client, document, location) {
  api = dereference(api, document)
  // The API passes on what a command said, so it promises nothing about it.
  if (saysNothing(api)) return
  if (api.anyOf) {
    for (const option of api.anyOf)
      compatible(option, client, document, location)
    return
  }
  if (client.anyOf) {
    assert(
      client.anyOf.some((option) => {
        try {
          compatible(api, option, document, location)
          return true
        } catch {
          return false
        }
      }),
      `${location}: incompatible union`,
    )
    return
  }
  if (client.type) {
    const accepted = Array.isArray(client.type) ? client.type : [client.type]
    assert(
      accepted.includes(api.type) ||
        (api.type === 'integer' && accepted.includes('number')),
      `${location}: ${api.type} not ${client.type}`,
    )
  }
  if (client.enum)
    assert(
      api.enum?.every((value) => client.enum.includes(value)),
      `${location}: enum drift`,
    )
  if (client.const !== undefined)
    assert(
      api.const === client.const ||
        (api.enum?.length === 1 && api.enum[0] === client.const),
      `${location}: constant drift`,
    )
  for (const key of client.required ?? []) {
    assert(
      api.properties?.[key] && api.required?.includes(key),
      `${location}: API no longer requires ${key}`,
    )
  }
  for (const [key, value] of Object.entries(client.properties ?? {})) {
    if (api.properties?.[key])
      compatible(api.properties[key], value, document, `${location}.${key}`)
  }
  if (client.items)
    compatible(api.items ?? {}, client.items, document, `${location}[]`)
}

/** Whether a call names the value of a route's parameter, as in host-looks/backups.look. */
function fills(route, called) {
  const [parts, words] = [route, called].map((path) => path.split('/'))
  return (
    parts.length === words.length &&
    parts.every((part, at) => part === words[at] || /^{.+}$/.test(part))
  )
}

export function checkContract(document, contract) {
  const paths = Object.keys(document.paths)
  const path =
    paths.find((path) => normalize(path) === contract.path) ??
    paths.find((path) => fills(path, contract.path))
  assert(path, `${contract.file}: API route missing ${contract.path}`)
  const operation = document.paths[path][contract.method]
  assert(
    operation,
    `${contract.file}: API method missing ${contract.method.toUpperCase()} ${path}`,
  )
  const successes = Object.entries(operation.responses).filter(([status]) =>
    /^2\d\d$/.test(status),
  )
  assert(successes.length, `${path}: no success response`)
  const client = z.toJSONSchema(contract.schema, {
    io: 'input',
    unrepresentable: 'any',
  })
  for (const [status, response] of successes) {
    if (contract.text) {
      const output = z.toJSONSchema(contract.schema, {
        io: 'output',
        unrepresentable: 'any',
      })
      assert(
        client.type === 'string' && output.type === 'string',
        `${path}: unrecognised text parser`,
      )
      if (status === '204') {
        assert(
          !response.content,
          `${path}: no-content response unexpectedly has a body`,
        )
        continue
      }
      const api = Object.values(response.content ?? {}).find(
        (media) => media.schema?.type === 'string',
      )?.schema
      assert(api, `${path}: API text success response has no string schema`)
      compatible(
        api,
        client,
        document,
        `${contract.method.toUpperCase()} ${path}`,
      )
      continue
    }
    const api = response.content?.['application/json']?.schema
    assert(
      api && Object.keys(api).length,
      `${path}: API success response has no schema`,
    )
    compatible(
      api,
      client,
      document,
      `${contract.method.toUpperCase()} ${path}`,
    )
  }
}
