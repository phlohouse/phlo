/** Built from packages/phlo-stencil/observatory_ui/pages.tsx by `npm run extensions`. Change it there. */
// \0rolldown/runtime.js
var __create = Object.create;
var __defProp = Object.defineProperty;
var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
var __getOwnPropNames = Object.getOwnPropertyNames;
var __getProtoOf = Object.getPrototypeOf;
var __hasOwnProp = Object.prototype.hasOwnProperty;
var __commonJSMin = (cb, mod) => () => (mod || (cb((mod = { exports: {} }).exports, mod, mod.exports), cb = null), mod.exports);
var __copyProps = (to, from, except, desc) => {
	if (from && typeof from === "object" || typeof from === "function") {
		for (let key of __getOwnPropNames(from)) if (!__hasOwnProp.call(to, key) && key !== except) {
			desc = __getOwnPropDesc(from, key);
			__defProp(to, key, {
				get: desc && desc.get && !desc.configurable ? desc.get : () => from[key],
				enumerable: !desc || desc.enumerable
			});
		}
	}
	return to;
};
var __toESM = (mod, isNodeMode, target) => (target = mod != null ? __create(__getProtoOf(mod)) : {}, __copyProps(isNodeMode || !mod || !mod.__esModule || !__hasOwnProp.call(mod, "default") ? __defProp(target, "default", {
	value: mod,
	enumerable: true
}) : target, mod));
// \0given:@phlo/observatory.cjs
var require_observatory = /* @__PURE__ */ __commonJSMin(((exports, module) => {
	module.exports = globalThis.__phloModules["@phlo/observatory"];
}));
// \0given:react.cjs
var require__given_react = /* @__PURE__ */ __commonJSMin(((exports, module) => {
	module.exports = globalThis.__phloModules["react"];
}));
// \0given:@tanstack/react-router.cjs
var require_react_router = /* @__PURE__ */ __commonJSMin(((exports, module) => {
	module.exports = globalThis.__phloModules["@tanstack/react-router"];
}));
// \0given:zod.cjs
var require__given_zod = /* @__PURE__ */ __commonJSMin(((exports, module) => {
	module.exports = globalThis.__phloModules["zod"];
}));
// ../../../phlo-stencil/observatory_ui/api.ts
var import__given_react$1 = /* @__PURE__ */ __toESM(require__given_react()), import__given_react = /* @__PURE__ */ __toESM(require__given_react(), 1);
var import_react_router = require_react_router();
var import_observatory = require_observatory();
var import__given_zod = require__given_zod();
var excel = {
	label: "An Excel workbook from your computer",
	accept: ".xlsx,.xlsm,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
	ends: /\.xls[xm]$/i,
	most: 0xa00000,
	other: "Choose an .xlsx or .xlsm workbook. Excel saves an older one as that.",
	big: "That workbook is bigger than 10 MB."
};
var problemSchema = import__given_zod.z.object({
	field: import__given_zod.z.string(),
	ref: import__given_zod.z.string().nullable(),
	message: import__given_zod.z.string()
});
var sheetSchema = import__given_zod.z.object({
	name: import__given_zod.z.string(),
	picture: import__given_zod.z.string().startsWith("data:image/png;base64,"),
	width: import__given_zod.z.number(),
	height: import__given_zod.z.number(),
	cut: import__given_zod.z.boolean(),
	ranges: import__given_zod.z.array(import__given_zod.z.object({
		label: import__given_zod.z.string(),
		ref: import__given_zod.z.string(),
		problem: import__given_zod.z.string().nullable(),
		left: import__given_zod.z.number(),
		top: import__given_zod.z.number(),
		right: import__given_zod.z.number(),
		bottom: import__given_zod.z.number()
	}))
});
var rowsSchema = import__given_zod.z.object({
	table: import__given_zod.z.string(),
	columns: import__given_zod.z.array(import__given_zod.z.object({
		name: import__given_zod.z.string(),
		type: import__given_zod.z.string()
	})),
	rows: import__given_zod.z.array(import__given_zod.z.array(import__given_zod.z.union([
		import__given_zod.z.string(),
		import__given_zod.z.number(),
		import__given_zod.z.boolean(),
		import__given_zod.z.null()
	]))),
	row_count: import__given_zod.z.number()
});
var lookSchema = import__given_zod.z.object({
	filename: import__given_zod.z.string(),
	layout: import__given_zod.z.string().nullable(),
	version: import__given_zod.z.string().nullable(),
	reason: import__given_zod.z.string().nullable(),
	problems: import__given_zod.z.array(problemSchema),
	tables: import__given_zod.z.array(rowsSchema),
	sheets: import__given_zod.z.array(sheetSchema)
});
var layoutNameSchema = import__given_zod.z.object({
	name: import__given_zod.z.string(),
	description: import__given_zod.z.string(),
	problem: import__given_zod.z.string().nullable(),
	loaded: import__given_zod.z.boolean(),
	workbook_count: import__given_zod.z.number()
});
var layoutSchema = layoutNameSchema.extend({
	env: import__given_zod.z.string(),
	text: import__given_zod.z.string(),
	folder: import__given_zod.z.string(),
	files: import__given_zod.z.array(import__given_zod.z.object({
		name: import__given_zod.z.string(),
		byte_count: import__given_zod.z.number(),
		modified_at: import__given_zod.z.string(),
		problems: import__given_zod.z.array(problemSchema),
		left_out: import__given_zod.z.boolean()
	})),
	tables: import__given_zod.z.array(import__given_zod.z.object({
		table: import__given_zod.z.string(),
		asset_id: import__given_zod.z.string()
	})),
	written: import__given_zod.z.array(import__given_zod.z.string())
});
var sent = async (file) => ({
	filename: file.name,
	content: await (0, import_observatory.base64)(file)
});
var getWorkbookLayouts = (env) => (0, import_observatory.given)((0, import_observatory.askApi)(`workbooks?${(0, import_observatory.query)({ env })}`, import__given_zod.z.object({ items: import__given_zod.z.array(layoutNameSchema) })));
var getWorkbookLayout = ({ env, name }) => (0, import_observatory.askApi)(`workbooks/${name}?${(0, import_observatory.query)({ env })}`, layoutSchema);
/** Read a workbook and draw it. Nothing is kept. */
var lookAtWorkbook = async ({ env, file, layout, text }) => (0, import_observatory.askApi)(`workbooks/look?${(0, import_observatory.query)({ env })}`, lookSchema, {
	method: "POST",
	body: {
		...await sent(file),
		layout,
		text,
		pictures: text === void 0
	}
});
var getWorkbook = ({ env, name, file }) => (0, import_observatory.askApi)(`workbooks/${name}/files/${encodeURIComponent(file)}?${(0, import_observatory.query)({ env })}`, lookSchema);
/** Where the browser gets the workbook as it is in its folder. */
var workbookFile = ({ env, name, file }) => (0, import_observatory.apiFile)(`workbooks/${name}/files/${encodeURIComponent(file)}/content?${(0, import_observatory.query)({ env })}`);
var createWorkbookLayout = async ({ env, name, text, file }) => (0, import_observatory.askApi)(`workbooks/${name}?${(0, import_observatory.query)({ env })}`, layoutSchema, {
	method: "POST",
	body: {
		text,
		workbook: await sent(file)
	}
});
var saveWorkbookLayout = ({ env, name, text }) => (0, import_observatory.askApi)(`workbooks/${name}?${(0, import_observatory.query)({ env })}`, layoutSchema, {
	method: "PUT",
	body: { text }
});
var addWorkbook = async ({ env, name, file, replace }) => (0, import_observatory.askApi)(`workbooks/${name}/files?${(0, import_observatory.query)({
	env,
	replace
})}`, layoutSchema, {
	method: "POST",
	body: await sent(file)
});
var setWorkbookAside = ({ env, name, file }) => (0, import_observatory.askApi)(`workbooks/${name}/files/${encodeURIComponent(file)}/set-aside?${(0, import_observatory.query)({ env })}`, layoutSchema, { method: "POST" });
/** Loads go on without these until they are corrected. */
var leaveWorkbooksOut = ({ env, name, files }) => (0, import_observatory.askApi)(`workbooks/${name}/leave-out?${(0, import_observatory.query)({ env })}`, layoutSchema, {
	method: "POST",
	body: { files }
});
var loadWorkbooks = ({ env, name }) => (0, import_observatory.given)((0, import_observatory.askApi)(`workbooks/${name}/load?${(0, import_observatory.query)({ env })}`, import__given_zod.z.object({
	state: import__given_zod.z.enum(["getting_ready", "started"]),
	run_id: import__given_zod.z.string().nullable()
}), { method: "POST" }));
var takeWorkbooksBack = ({ env, name }) => (0, import_observatory.askApi)(`workbooks/${name}?${(0, import_observatory.query)({ env })}`, import__given_zod.z.object({
	name: import__given_zod.z.string(),
	tables_removed: import__given_zod.z.array(import__given_zod.z.string()),
	files_kept: import__given_zod.z.array(import__given_zod.z.string())
}), { method: "DELETE" });
// ../../../phlo-stencil/observatory_ui/use-once.ts
/** Reads something a single time, for a page where someone works with what it said. */
function useOnce(read) {
	const [got, setGot] = import__given_react$1.useState({
		value: null,
		error: null
	});
	const start = import__given_react$1.useEffectEvent(read);
	import__given_react$1.useEffect(() => {
		let here = true;
		start().then((value) => {
			if (here) setGot({
				value,
				error: null
			});
		}, (reason) => {
			if (here) setGot({
				value: null,
				error: (0, import_observatory.errorWords)(reason)
			});
		});
		return () => {
			here = false;
		};
	}, []);
	return got;
}
// ../../../phlo-stencil/observatory_ui/words.ts
/** The words of the pages about Excel workbooks, and what an address says. */
/** Something that the address says, if it says it in words. */
var word = (value) => typeof value === "string" && value ? value : void 0;
/** The way back to the layouts, above each page. */
var layouts = {
	label: "Excel",
	to: "/sources",
	search: { tab: "workbooks" }
};
/** "Lab report 2026-12.xlsx" is about a "lab_report". */
var layoutName = (filename) => {
	const name = (0, import_observatory.suggestedName)(filename).slice(0, 41).replace(/_+$/, "");
	return name === "my_table" ? "my_form" : name;
};
function layoutNameProblem(name, taken) {
	if (taken.includes(name)) return "There is a layout with that name already.";
	return /^[a-z][a-z0-9_]{0,40}$/.test(name) ? null : "Start with a letter. Use small letters, numbers and _ only.";
}
/** The workbooks that stop the load, those it goes on without, and those that fit. */
var sorted = (files) => ({
	wrong: files.filter((file) => !file.left_out && file.problems.length),
	leftOut: files.filter((file) => file.left_out),
	fit: files.filter((file) => !file.left_out && !file.problems.length)
});
function layoutWords({ files, tables }) {
	const into = `${(0, import_observatory.counted)(files.filter((file) => !file.left_out).length, "workbook")} into ${(0, import_observatory.counted)(tables.length, "table")}`;
	const { wrong, leftOut } = sorted(files);
	return [
		into,
		wrong.length && `${wrong.length} to correct`,
		leftOut.length && `${leftOut.length} left out`
	].filter(Boolean).join(", ");
}
// node_modules/lucide-react/dist/esm/shared/src/utils/toKebabCase.mjs
var toKebabCase = (value) => {
	if (/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(value)) return value;
	return (value.match(/\d+[xX]\d+|[A-Z]?[a-z]+|[A-Z]|\d+/g) ?? []).join("-").toLowerCase();
};
// node_modules/lucide-react/dist/esm/shared/src/utils/toLucideIconData.mjs
function toLucideIconData(iconName, iconNode, aliases = []) {
	if (iconNode == null) throw new Error("[lucide]: iconNode is required when icon name is used");
	return {
		name: toKebabCase(iconName),
		size: 24,
		node: iconNode,
		...aliases.length > 0 ? { aliases } : {}
	};
}
// node_modules/lucide-react/dist/esm/shared/src/utils/toCamelCase.mjs
var toCamelCase = (string) => {
	let out = "";
	let upperNext = false;
	for (const ch of string) {
		if (ch === "-" || ch === "_" || ch <= " ") {
			upperNext = out.length > 0;
			continue;
		}
		if (out.length === 0) out += ch.toLowerCase();
		else out += upperNext ? ch.toUpperCase() : ch;
		upperNext = false;
	}
	return out;
};
// node_modules/lucide-react/dist/esm/shared/src/utils/toPascalCase.mjs
var toPascalCase = (string) => {
	const camelCase = toCamelCase(string);
	return camelCase.charAt(0).toUpperCase() + camelCase.slice(1);
};
// node_modules/lucide-react/dist/esm/shared/src/utils/mergeClasses.mjs
var mergeClasses = (...classes) => {
	const tokens = /* @__PURE__ */ new Set();
	for (const cls of classes) {
		if (typeof cls !== "string") continue;
		for (const token of cls.split(/\s+/)) if (token) tokens.add(token);
	}
	return [...tokens].join(" ");
};
// node_modules/lucide-react/dist/esm/shared/src/build/defaultAttributes.mjs
var defaultAttributes = {
	xmlns: "http://www.w3.org/2000/svg",
	width: 24,
	height: 24,
	viewBox: "0 0 24 24",
	fill: "none",
	stroke: "currentColor",
	"stroke-width": 2,
	"stroke-linecap": "round",
	"stroke-linejoin": "round"
};
// node_modules/lucide-react/dist/esm/shared/src/build/buildLucideIconNode.mjs
function isDefined(value) {
	return value !== null && value !== void 0;
}
function buildLucideIconNode(icon, params = {}) {
	const attributeNames = params.attributeNames ?? {};
	const getAttributeName = (attributeName) => attributeNames[attributeName] ?? attributeName;
	const viewBoxWidth = icon.size ?? icon.width ?? defaultAttributes["width"];
	const viewBoxHeight = icon.size ?? icon.height ?? defaultAttributes["height"];
	const aliasClassNames = icon.aliases?.filter((alias) => typeof alias === "string" && alias.trim() !== "").map((alias) => `lucide-${alias}`) ?? [];
	const iconClassNames = [...icon.name ? [`lucide-${icon.name}`] : [], ...aliasClassNames];
	const classNamesFromClassName = params.className?.split(" ").filter(Boolean) ?? [];
	const className = params.includeDefaultClasses === false ? mergeClasses(...classNamesFromClassName) : mergeClasses("lucide", ...iconClassNames, ...classNamesFromClassName);
	let calculatedStrokeWidth = params.strokeWidth ?? defaultAttributes["stroke-width"];
	if (params.absoluteStrokeWidth) {
		const scaled = Number(calculatedStrokeWidth) * Number(icon.size ?? icon.width ?? defaultAttributes["width"]) / Number(params.size ?? params.width ?? defaultAttributes["width"]);
		if (Number.isFinite(scaled)) calculatedStrokeWidth = scaled;
	}
	return [
		"svg",
		{
			...Object.entries(defaultAttributes).reduce((attrs, [attrName, value]) => {
				attrs[getAttributeName(attrName)] = value;
				return attrs;
			}, {}),
			..."color" in params && params.color && { [getAttributeName("stroke")]: params.color },
			..."size" in params && isDefined(params.size) && {
				[getAttributeName("width")]: params.size,
				[getAttributeName("height")]: params.size
			},
			..."width" in params && isDefined(params.width) && { [getAttributeName("width")]: params.width },
			..."height" in params && isDefined(params.height) && { [getAttributeName("height")]: params.height },
			[getAttributeName("stroke-width")]: calculatedStrokeWidth,
			...className && { [getAttributeName("class")]: className },
			[getAttributeName("viewBox")]: `0 0 ${viewBoxWidth} ${viewBoxHeight}`,
			...params.hasA11yProp === false ? { [getAttributeName("aria-hidden")]: "true" } : {},
			..."attributes" in params && params.attributes
		},
		icon.node.map((child) => {
			const [name, attrs, children] = child;
			const nextAttrs = params.nonScalingStroke ? {
				[getAttributeName("vector-effect")]: "non-scaling-stroke",
				...attrs
			} : attrs;
			return children ? [
				name,
				nextAttrs,
				children
			] : [name, nextAttrs];
		})
	];
}
// node_modules/lucide-react/dist/esm/shared/src/build/buildLucideIconForReact.mjs
function buildLucideIconForReact(icon, params = {}) {
	return buildLucideIconNode(icon, {
		...params,
		attributeNames: {
			...params.attributeNames,
			class: "className",
			"stroke-width": "strokeWidth",
			"stroke-linecap": "strokeLinecap",
			"stroke-linejoin": "strokeLinejoin",
			"vector-effect": "vectorEffect"
		}
	});
}
// node_modules/lucide-react/dist/esm/shared/src/utils/hasA11yProp.mjs
var hasA11yProp = (props) => {
	if (props == null || typeof props !== "object") return false;
	for (const prop in props) if (Object.prototype.hasOwnProperty.call(props, prop) && (prop.startsWith("aria-") || prop === "role" || prop === "title") && props[prop] != null) return true;
	return false;
};
// node_modules/lucide-react/dist/esm/context.mjs
var LucideContext = (0, import__given_react.createContext)({});
var useLucideContext = () => (0, import__given_react.useContext)(LucideContext);
// node_modules/lucide-react/dist/esm/Icon.mjs
/**
* @license lucide-react v1.98.0 - ISC
*
* This source code is licensed under the ISC license.
* See the LICENSE file in the root directory of this source tree.
*/
var Icon = (0, import__given_react.forwardRef)(({ color, size, width, height, strokeWidth, absoluteStrokeWidth, nonScalingStroke, className = "", children, iconNode = [], icon = {
	node: iconNode,
	aliases: [],
	size: 24
}, ...rest }, ref) => {
	const { size: contextSize = 24, strokeWidth: contextStrokeWidth = 2, absoluteStrokeWidth: contextAbsoluteStrokeWidth = false, nonScalingStroke: contextNonScalingStroke = false, color: contextColor = "currentColor", className: contextClass = "" } = useLucideContext() ?? {};
	const hasAccessibleProp = hasA11yProp(rest);
	const [name, svgAttributes, builtIconNode = []] = buildLucideIconForReact(icon, {
		color: color ?? contextColor,
		width: width ?? size ?? contextSize,
		height: height ?? size ?? contextSize,
		strokeWidth: strokeWidth ?? contextStrokeWidth,
		absoluteStrokeWidth: absoluteStrokeWidth ?? contextAbsoluteStrokeWidth,
		nonScalingStroke: nonScalingStroke ?? contextNonScalingStroke,
		className: mergeClasses(contextClass, className),
		hasA11yProp: hasAccessibleProp,
		attributes: rest
	});
	return (0, import__given_react.createElement)(name, {
		ref,
		...svgAttributes
	}, [...builtIconNode.map(([tag, attrs]) => (0, import__given_react.createElement)(tag, attrs)), ...Array.isArray(children) ? children : [children]]);
});
// node_modules/lucide-react/dist/esm/createLucideIcon.mjs
function createLucideIcon(iconDataOrName, iconNode = [], aliases = []) {
	const iconData = typeof iconDataOrName === "string" ? toLucideIconData(iconDataOrName, iconNode, aliases) : iconDataOrName;
	const Component = (0, import__given_react.forwardRef)(({ className, ...props }, ref) => (0, import__given_react.createElement)(Icon, {
		ref,
		icon: iconData,
		className,
		...props
	}));
	if (iconData.name) Component.displayName = toPascalCase(iconData.name);
	return Component;
}
// node_modules/lucide-react/dist/esm/icons/check.mjs
var __iconData$5 = {
	name: "check",
	size: 24,
	node: [["path", {
		d: "M20 6 9 17l-5-5",
		key: "1gmf2c"
	}]]
};
__iconData$5.node;
var Check = createLucideIcon(__iconData$5);
// node_modules/lucide-react/dist/esm/icons/ellipsis.mjs
var __iconData$4 = {
	name: "ellipsis",
	size: 24,
	node: [
		["circle", {
			cx: "12",
			cy: "12",
			r: "1",
			key: "41hilf"
		}],
		["circle", {
			cx: "19",
			cy: "12",
			r: "1",
			key: "1wjl8i"
		}],
		["circle", {
			cx: "5",
			cy: "12",
			r: "1",
			key: "1pcz8c"
		}]
	],
	aliases: ["more-horizontal"]
};
__iconData$4.node;
var Ellipsis = createLucideIcon(__iconData$4);
// node_modules/lucide-react/dist/esm/icons/file-spreadsheet.mjs
var __iconData$3 = {
	name: "file-spreadsheet",
	size: 24,
	node: [
		["path", {
			d: "M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z",
			key: "1oefj6"
		}],
		["path", {
			d: "M14 2v5a1 1 0 0 0 1 1h5",
			key: "wfsgrz"
		}],
		["path", {
			d: "M8 13h2",
			key: "yr2amv"
		}],
		["path", {
			d: "M14 13h2",
			key: "un5t4a"
		}],
		["path", {
			d: "M8 17h2",
			key: "2yhykz"
		}],
		["path", {
			d: "M14 17h2",
			key: "10kma7"
		}]
	]
};
__iconData$3.node;
var FileSpreadsheet = createLucideIcon(__iconData$3);
// node_modules/lucide-react/dist/esm/icons/panel-right.mjs
var __iconData$2 = {
	name: "panel-right",
	size: 24,
	node: [["rect", {
		width: "18",
		height: "18",
		x: "3",
		y: "3",
		rx: "2",
		key: "afitv7"
	}], ["path", {
		d: "M15 3v18",
		key: "14nvp0"
	}]]
};
__iconData$2.node;
var PanelRight = createLucideIcon(__iconData$2);
// node_modules/lucide-react/dist/esm/icons/triangle-exclamation-point.mjs
var __iconData$1 = {
	name: "triangle-exclamation-point",
	size: 24,
	node: [
		["path", {
			d: "m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3",
			key: "wmoenq"
		}],
		["path", {
			d: "M12 9v4",
			key: "juzpu7"
		}],
		["path", {
			d: "M12 17h.01",
			key: "p32p05"
		}]
	],
	aliases: ["alert-triangle", "triangle-alert"]
};
__iconData$1.node;
var TriangleExclamationPoint = createLucideIcon(__iconData$1);
// node_modules/lucide-react/dist/esm/icons/undo-2.mjs
var __iconData = {
	name: "undo-2",
	size: 24,
	node: [["path", {
		d: "M9 14 4 9l5-5",
		key: "102s5s"
	}], ["path", {
		d: "M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5 5.5 5.5 0 0 1-5.5 5.5H11",
		key: "1hiwst"
	}]]
};
__iconData.node;
var Undo2 = createLucideIcon(__iconData);
// ../../../phlo-stencil/observatory_ui/layout-frame.tsx
/** The editor that comes with the package that reads workbooks, in a frame. */
var import_jsx_runtime = (/* @__PURE__ */ __commonJSMin(((exports, module) => {
	module.exports = globalThis.__phloModules["react/jsx-runtime"];
})))();
var said = import__given_zod.z.discriminatedUnion("type", [
	import__given_zod.z.object({ type: import__given_zod.z.literal("stencil:ready") }),
	import__given_zod.z.object({
		type: import__given_zod.z.literal("stencil:change"),
		schema: import__given_zod.z.string(),
		version: import__given_zod.z.string().optional()
	}),
	import__given_zod.z.object({
		type: import__given_zod.z.literal("stencil:workbook"),
		filename: import__given_zod.z.string(),
		workbook: import__given_zod.z.instanceof(ArrayBuffer)
	}),
	import__given_zod.z.object({
		type: import__given_zod.z.literal("stencil:state"),
		canUndo: import__given_zod.z.boolean(),
		advanced: import__given_zod.z.boolean(),
		selected: import__given_zod.z.object({
			name: import__given_zod.z.string(),
			column: import__given_zod.z.string().nullable()
		}).nullable()
	})
]);
/**
* Shows a workbook with a name on each value that phlo reads. `onChange` gets the layout as text,
* once when it is open and then after every edit, and the kind of the form that the sheet shows.
*/
function LayoutFrame({ ref, name, workbook, start, onChange, onWorkbook, onState }) {
	const frame = import__given_react$1.useRef(null);
	const { theme } = (0, import_observatory.useTheme)();
	const id = (0, import_observatory.usePane)()?.id;
	const change = (0, import_observatory.usePanes)()?.change;
	const opened = import__given_react$1.useRef({
		name,
		workbook,
		start,
		theme
	});
	const tell = import__given_react$1.useEffectEvent(onChange);
	const tellWorkbook = import__given_react$1.useEffectEvent(onWorkbook);
	const tellState = import__given_react$1.useEffectEvent(onState);
	import__given_react$1.useImperativeHandle(ref, () => {
		const ask = (message) => frame.current?.contentWindow?.postMessage(message, window.location.origin);
		return {
			undo: () => ask({ type: "stencil:undo" }),
			advanced: (open) => ask({
				type: "stencil:advanced",
				open
			}),
			show: (mark, column) => ask({
				type: "stencil:show",
				name: mark,
				column
			})
		};
	}, []);
	import__given_react$1.useEffect(() => {
		const listen = (event) => {
			const page = frame.current?.contentWindow;
			if (!page || event.source !== page) return;
			if (event.origin !== window.location.origin) return;
			const message = said.safeParse(event.data);
			if (!message.success) return;
			if (message.data.type === "stencil:change") {
				tell(message.data.schema, message.data.version);
				return;
			}
			if (message.data.type === "stencil:workbook") {
				const { workbook: data, filename } = message.data;
				tellWorkbook(new File([data], filename));
				return;
			}
			if (message.data.type === "stencil:state") {
				const { type: _, ...state } = message.data;
				tellState(state);
				return;
			}
			const { workbook: file, start: schema, ...rest } = opened.current;
			file.arrayBuffer().then((data) => page.postMessage({
				type: "stencil:open",
				app: "phlo",
				workbook: data,
				schema,
				...rest
			}, window.location.origin, [data]));
		};
		window.addEventListener("message", listen);
		return () => window.removeEventListener("message", listen);
	}, []);
	import__given_react$1.useEffect(() => {
		opened.current.theme = theme;
		frame.current?.contentWindow?.postMessage({
			type: "stencil:theme",
			theme
		}, window.location.origin);
	}, [theme]);
	import__given_react$1.useEffect(() => {
		const onBlur = () => {
			if (id !== void 0 && document.activeElement === frame.current) change?.((now) => now.focused === id ? now : {
				...now,
				focused: id
			});
		};
		window.addEventListener("blur", onBlur);
		return () => window.removeEventListener("blur", onBlur);
	}, [id, change]);
	return /* @__PURE__ */ (0, import_jsx_runtime.jsx)("iframe", {
		ref: frame,
		src: (0, import_observatory.apiFile)("workbook-editor/index.html#embed"),
		title: `${workbook.name}, to mark what phlo reads`,
		className: "min-h-[60vh] w-full flex-1 border-0 bg-background @two/page:min-h-0"
	});
}
// ../../../phlo-stencil/observatory_ui/workbook-look.tsx
/** What phlo reads in a workbook: a picture of it, what is wrong, and the rows of each table. */
/** What tells apart the places on a sheet: a wrong cell has the name of the range that it is in. */
var placeOf = (label, ref) => `${label}:${ref ?? ""}`;
/** The name of the value or table that a place is in. */
var markOf = (place) => place.slice(0, place.indexOf(":"));
var manyProblems = 20;
/** Everything that is wrong with a workbook, to correct in Excel or in the layout. */
function WorkbookProblems({ problems, picked, onPick }) {
	const [all, setAll] = import__given_react$1.useState(false);
	return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("ul", {
		"aria-label": "What is wrong",
		className: "m-0 list-none p-0",
		children: [(all ? problems : problems.slice(0, manyProblems)).map(({ field, ref, message }) => {
			const says = /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("span", {
				className: "flex min-w-0 flex-wrap items-baseline gap-x-2 [overflow-wrap:anywhere]",
				children: [
					field ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
						className: "font-medium",
						children: field
					}) : null,
					ref ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
						className: "font-mono text-[12px] text-text-3",
						children: ref
					}) : null,
					/* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
						className: "text-bad-text",
						children: message
					})
				]
			});
			return /* @__PURE__ */ (0, import_jsx_runtime.jsx)("li", {
				className: "border-b border-line-soft px-3 py-1 text-[13px] last:border-b-0",
				children: onPick && field ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Button, {
					variant: "bare",
					size: "none",
					"aria-pressed": picked === placeOf(field, ref),
					onClick: () => onPick(placeOf(field, ref)),
					children: says
				}) : says
			}, `${field}:${ref}:${message}`);
		}), !all && problems.length > manyProblems ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)("li", {
			className: "px-3 py-1",
			children: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.Button, {
				variant: "outline",
				size: "sm",
				onClick: () => setAll(true),
				children: ["Show all ", problems.length]
			})
		}) : null]
	});
}
var typeWords = {
	str: "Text",
	int: "Whole number",
	float: "Number",
	bool: "Yes or no",
	date: "Date",
	datetime: "Date and time"
};
var cellWords = (value) => typeof value === "number" ? String(value) : typeof value === "boolean" ? value ? "yes" : "no" : value;
function WorkbookTable({ table }) {
	const columns = table.columns.map(({ name, type }, index) => ({
		key: name,
		head: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("span", {
			className: (0, import_observatory.cn)("flex flex-col pt-1 pb-0.5 leading-tight", ["int", "float"].includes(type) && "items-end"),
			children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
				className: "font-mono text-foreground",
				children: name
			}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
				className: "text-[11.5px] font-normal",
				children: typeWords[type] ?? type
			})]
		}),
		kind: ["int", "float"].includes(type) ? "number" : "text",
		cell: (row) => cellWords(row[index] ?? null) ?? /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
			className: "text-faint",
			children: "–"
		})
	}));
	return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Block, {
		flush: true,
		title: /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
			className: "font-mono",
			children: table.table
		}),
		aside: table.rows.length < table.row_count ? `First ${table.rows.length} of ${(0, import_observatory.counted)(table.row_count, "row")}` : (0, import_observatory.counted)(table.row_count, "row"),
		children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.DataTable, {
			frameless: true,
			label: `Rows for ${table.table}`,
			columns,
			rows: table.rows,
			empty: "This workbook has no rows for it."
		})
	});
}
var marked = (ranges) => new Set(ranges.map(({ label }) => label)).size;
var least = .35;
/** The sheet as Excel shows it, with a frame around each value that phlo reads. */
function Sheet({ sheet, picked, onPick }) {
	const frame = import__given_react$1.useRef(null);
	import__given_react$1.useEffect(() => {
		frame.current?.querySelector("[aria-pressed=true]")?.scrollIntoView({
			block: "nearest",
			inline: "nearest"
		});
	}, [picked, sheet]);
	const part = (value, of) => `${value / of * 100}%`;
	return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
		className: "overflow-x-auto",
		ref: frame,
		children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
			className: "relative",
			style: {
				width: "100%",
				minWidth: sheet.width * least,
				maxWidth: sheet.width
			},
			children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("img", {
				src: sheet.picture,
				width: sheet.width,
				height: sheet.height,
				alt: `The sheet ${sheet.name}, with ${(0, import_observatory.counted)(marked(sheet.ranges), "marked place")}`,
				className: "block h-auto w-full bg-white"
			}), sheet.ranges.map(({ label, ref, problem, ...area }) => /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Button, {
				variant: "bare",
				size: "none",
				"aria-pressed": picked === placeOf(label, ref),
				"aria-label": `${label}, ${ref}${problem ? `: ${problem}` : ""}`,
				title: `${label} · ${ref}${problem ? `\n${problem}` : ""}`,
				onClick: () => onPick(placeOf(label, ref)),
				className: (0, import_observatory.cn)("absolute rounded-[2px]", picked === placeOf(label, ref) && (problem ? "outline-3 outline-bad-text" : "outline-3 outline-primary")),
				style: {
					left: part(area.left, sheet.width),
					top: part(area.top, sheet.height),
					width: part(area.right - area.left, sheet.width),
					height: part(area.bottom - area.top, sheet.height)
				}
			}, placeOf(label, ref)))]
		}), sheet.cut ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListPad, {
			className: "text-[12.5px] text-muted-foreground",
			children: "The picture stops here. phlo reads the rest of the sheet too."
		}) : null]
	});
}
function WorkbookPicture({ sheets, picked, onPick }) {
	const [chosen, setChosen] = import__given_react$1.useState();
	const [followed, setFollowed] = import__given_react$1.useState(picked);
	if (picked !== followed) {
		setFollowed(picked);
		const on = sheets.find(({ ranges }) => ranges.some(({ label, ref }) => placeOf(label, ref) === picked));
		if (on) setChosen(on.name);
	}
	const sheet = sheets.find(({ name }) => name === chosen) ?? sheets.find(({ ranges }) => ranges.some(({ problem }) => problem)) ?? sheets[0];
	if (!sheet) return null;
	return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [sheets.length > 1 ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListPad, {
		className: "border-b border-line",
		children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Segmented, {
			"aria-label": "Sheet",
			value: sheet.name,
			onValueChange: setChosen,
			options: sheets.map(({ name }) => ({
				value: name,
				label: name
			}))
		})
	}) : null, /* @__PURE__ */ (0, import_jsx_runtime.jsx)(Sheet, {
		sheet,
		picked,
		onPick
	}, sheet.name)] });
}
/** The picture, with what is wrong above it and the rows below. */
function WorkbookLooked({ look }) {
	const [picked, setPicked] = import__given_react$1.useState();
	const { problems, sheets, tables } = look;
	const pick = (place) => setPicked((now) => now === place ? void 0 : place);
	return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [
		problems.length ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Block, {
			flush: true,
			title: `${(0, import_observatory.counted)(problems.length, "thing")} to correct`,
			aside: "It is not loaded until then",
			children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(WorkbookProblems, {
				problems,
				picked,
				onPick: sheets.length ? pick : void 0
			})
		}) : null,
		sheets.length ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Block, {
			flush: true,
			title: "What phlo reads",
			aside: (0, import_observatory.counted)(sheets.reduce((all, { ranges }) => all + marked(ranges), 0), "place"),
			children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(WorkbookPicture, {
				sheets,
				picked,
				onPick: pick
			})
		}) : null,
		tables.map((table) => /* @__PURE__ */ (0, import_jsx_runtime.jsx)(WorkbookTable, { table }, table.table)),
		!problems.length && !tables.length ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListPad, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Said, { children: "This layout reads nothing from the workbook." }) }) : null
	] });
}
// ../../../phlo-stencil/observatory_ui/layout-draft.tsx
/** Someone marks the values on a workbook, and sees beside it the tables that this gives. */
/** Says which kind of the form a workbook is. phlo fills it in, so nobody marks it. */
var versionColumn = "stencil_version";
var pause = 500;
/** Reads the workbook with what the layout says, a moment after it changed. */
function useLook(env, name, workbook, text) {
	const [seen, setSeen] = import__given_react$1.useState(null);
	import__given_react$1.useEffect(() => {
		if (text === null) return;
		let current = true;
		const timer = window.setTimeout(() => {
			lookAtWorkbook({
				env,
				layout: name,
				text,
				file: workbook
			}).then((answer) => {
				if (current) setSeen({
					text,
					look: answer.state === "ok" ? answer.data : null,
					refused: answer.state === "refused" ? answer.message : null
				});
			}, (reason) => {
				if (current) setSeen({
					text,
					look: null,
					refused: (0, import_observatory.errorWords)(reason)
				});
			});
		}, pause);
		return () => {
			current = false;
			window.clearTimeout(timer);
		};
	}, [
		env,
		name,
		workbook,
		text
	]);
	return seen;
}
/** What the layout gives as it is now, once phlo has read the workbook with it. */
function given(seen, text) {
	const tables = seen?.look?.tables.length ?? 0;
	const fits = seen?.text === text && tables > 0 && !seen?.look?.problems.length;
	return {
		fits,
		tables: fits ? tables : 0
	};
}
/** One table that the layout gives: its columns, and what the first row holds. */
function Reads({ table, picked, onShow }) {
	const [first] = table.rows;
	const rows = table.columns.map(({ name, type }, index) => ({
		name,
		type: typeWords[type] ?? type,
		value: cellWords(first?.[index] ?? null)
	})).filter(({ name }) => name !== versionColumn);
	return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.DataTable, {
		frameless: true,
		label: `What ${table.table} gets`,
		rowKey: ({ name }) => name,
		isSelected: ({ name }) => name === picked,
		columns: [
			{
				key: "name",
				head: "Column",
				kind: "code",
				width: "126px",
				heads: true,
				title: ({ name }) => name,
				cell: ({ name }) => /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.RowButton, {
					"aria-pressed": name === picked,
					onClick: () => onShow(name),
					children: name
				})
			},
			{
				key: "type",
				head: "Read as",
				width: "110px",
				className: "text-muted-foreground",
				cell: ({ type }) => type
			},
			{
				key: "value",
				head: /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
					className: "block text-right",
					children: "First row"
				}),
				width: "100px",
				className: "text-right",
				cell: ({ value }) => value ?? /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
					className: "text-faint",
					children: "–"
				})
			}
		],
		rows
	});
}
/** Everything that the layout gives as it is now, or what stands in the way. */
function Panel({ name, seen, kind, picked, onShow }) {
	const problems = seen?.look?.problems ?? [];
	const tables = seen?.look?.tables ?? [];
	if (!seen) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListPad, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Said, { children: "Reading the workbook…" }) });
	if (seen.refused) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListPad, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Notice, {
		tone: "warn",
		children: seen.refused
	}) });
	if (problems.length) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(WorkbookProblems, {
		problems,
		onPick: (place) => onShow(markOf(place))
	});
	const read = seen.look;
	const other = kind && read?.version && read.version !== kind;
	const blocks = tables.map((table) => {
		const values = table.table === name;
		const mark = table.table.slice(name.length + 1);
		return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Block, {
			flush: true,
			title: /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
				className: "font-mono",
				children: table.table
			}),
			aside: values ? "1 row for each workbook" : (0, import_observatory.counted)(table.row_count, "row"),
			children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(Reads, {
				table,
				picked: values ? picked?.name ?? null : picked?.name === mark ? picked.column : null,
				onShow: (column) => values ? onShow(column) : onShow(mark, column)
			})
		}, table.table);
	});
	return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [other ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListPad, {
		className: "border-b border-line",
		children: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.Said, { children: [
			"The sheet shows the kind “",
			kind,
			"”. What follows is from",
			" ",
			read.filename,
			", which is the kind “",
			read.version,
			"”."
		] })
	}) : null, blocks] });
}
/** What someone can do with the sheet, which is in a frame of its own. */
function SheetButtons({ editor, state, beside, onBeside }) {
	const advanced = state?.advanced ?? false;
	return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [
		/* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.Button, {
			variant: "ghost",
			disabled: !state?.canUndo,
			onClick: () => editor.current?.undo(),
			children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(Undo2, {}), " Undo"]
		}),
		/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Button, {
			variant: "ghost",
			disabled: state === null,
			"aria-pressed": advanced,
			onClick: () => editor.current?.advanced(!advanced),
			children: "Advanced"
		}),
		advanced ? null : /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Button, {
			variant: "ghost",
			size: "icon",
			"aria-label": "What phlo reads",
			title: beside ? "Hide what phlo reads" : "Show what phlo reads",
			"aria-pressed": beside,
			onClick: () => onBeside(!beside),
			children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(PanelRight, {})
		})
	] });
}
function LayoutDraft({ env, name, workbook, start, saved, header, actions, above }) {
	const editor = import__given_react$1.useRef(null);
	const [text, setText] = import__given_react$1.useState(null);
	const [kind, setKind] = import__given_react$1.useState();
	const [state, setState] = import__given_react$1.useState(null);
	const [beside, setBeside] = import__given_react$1.useState(true);
	const first = import__given_react$1.useRef(void 0);
	const [own, setOwn] = import__given_react$1.useState(null);
	const seen = useLook(env, name, own ?? workbook, text);
	const [changed, setChanged] = import__given_react$1.useState(false);
	const unsaved = () => changed && !saved.current;
	(0, import_react_router.useBlocker)({
		shouldBlockFn: () => unsaved() && !window.confirm("Leave this page? What you marked is not saved."),
		enableBeforeUnload: unsaved
	});
	const advanced = state?.advanced ?? false;
	return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageHeader, {
		...header,
		meta: own ? `On ${own.name}` : header.meta,
		actions: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(SheetButtons, {
			editor,
			state,
			beside,
			onBeside: setBeside
		}), actions({
			text,
			changed,
			...given(seen, text)
		})] })
	}), /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
		className: "flex min-h-0 flex-1 flex-col overflow-y-auto @two/page:flex-row @two/page:overflow-hidden",
		children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(LayoutFrame, {
			ref: editor,
			name,
			workbook,
			start,
			onState: setState,
			onWorkbook: setOwn,
			onChange: (next, shown) => {
				first.current ??= next;
				setText(next);
				setKind(shown);
				if (next !== first.current) setChanged(true);
			}
		}), beside && !advanced ? /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.SidePanel, {
			name: "workbook-layout",
			usual: 340,
			"aria-label": "What phlo reads",
			className: "gap-0 p-0 @two/page:px-0",
			children: [
				above ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListPad, {
					className: "border-b border-line",
					children: above
				}) : null,
				own ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListPad, {
					className: "border-b border-line",
					children: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.Said, { children: [
						"The sheet shows ",
						own.name,
						". It is only here to mark the new kind, so add it on the page of the form after you save."
					] })
				}) : null,
				/* @__PURE__ */ (0, import_jsx_runtime.jsx)(Panel, {
					name,
					seen,
					kind,
					picked: state?.selected ?? null,
					onShow: (mark, column) => editor.current?.show(mark, column)
				})
			]
		}) : null]
	})] });
}
// ../../../phlo-stencil/observatory_ui/none.tsx
/** Says that a layout is not there, or why it could not be read. */
var NoLayout = ({ env, answer, error }) => {
	const refused = answer?.state === "refused" ? answer : null;
	const why = error ?? (refused?.status === 404 ? null : refused?.message);
	return why ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListPad, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PanelUnavailable, {
		title: "Excel workbooks",
		message: why
	}) }) : /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Missing, {
		title: "There are no workbooks with that layout",
		action: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_react_router.Link, {
			to: "/sources",
			search: {
				env,
				tab: "workbooks"
			},
			children: "See the other layouts"
		}),
		children: "It was taken back, or it has another name now."
	});
};
// ../../../phlo-stencil/observatory_ui/use-workbooks.ts
/** Changes a folder of workbooks, loads it, and opens the page that follows the load. */
var wait = 1500;
var patience = 60;
/** The orchestrator has to notice tables that were just made before it can load them. */
async function startLoad(env, name) {
	for (let tries = 0; tries < patience; tries += 1) {
		const { run_id: run } = await loadWorkbooks({
			env,
			name
		});
		if (run) return run;
		await new Promise((resolve) => setTimeout(resolve, wait));
	}
	throw new Error("The tables are made, but they are taking long to get ready. Choose Load now in a minute.");
}
function useWorkbooks(env) {
	const navigate = (0, import_react_router.useNavigate)();
	const [doing, setDoing] = import__given_react$1.useState(null);
	const [error, setError] = import__given_react$1.useState(null);
	/** Makes a change first, if there is one. True once the load has started. */
	const load = async (name, change, done) => {
		setError(null);
		try {
			if (change) {
				setDoing("change");
				const answer = await change();
				if (answer.state === "refused") {
					setError(answer.message);
					return false;
				}
				done?.();
				(0, import_observatory.readAgain)("workbooks", env);
			}
			setDoing("load");
			const run = await startLoad(env, name).catch((reason) => {
				if (!change) throw reason;
			});
			await navigate((0, import_observatory.leadsTo)(`/workbooks/${name}`, {
				env,
				run
			}));
			return true;
		} catch (reason) {
			setError((0, import_observatory.errorWords)(reason));
			return false;
		} finally {
			setDoing(null);
		}
	};
	return {
		doing,
		error,
		setError,
		load
	};
}
// ../../../phlo-stencil/observatory_ui/edit.tsx
/** Changes where phlo finds the values in workbooks with one layout. */
/** What someone is marking is not read again under their hands, so this reads the layout once. */
function Edit({ env, name, search }) {
	const { value, error } = useOnce(() => getWorkbookLayout({
		env,
		name
	}));
	if (!value && !error) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageSkeleton, {});
	return value?.state === "ok" ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(EditLayout, {
		env,
		layout: value.data,
		file: word(search.file)
	}) : /* @__PURE__ */ (0, import_jsx_runtime.jsx)(NoLayout, {
		env,
		answer: value ?? void 0,
		error
	});
}
/** Gets the workbook from its folder, which the browser then hands to the editor. */
function useStored(env, name, filename) {
	const [stored, setStored] = import__given_react$1.useState(null);
	const [error, setError] = import__given_react$1.useState(null);
	import__given_react$1.useEffect(() => {
		if (filename === void 0) return;
		const leaving = new AbortController();
		const get = async () => {
			const answer = await fetch(workbookFile({
				env,
				name,
				file: filename
			}), { signal: leaving.signal });
			if (!answer.ok) throw new Error("The workbook could not be read.");
			setStored(new File([await answer.blob()], filename));
		};
		get().catch((reason) => {
			if (!leaving.signal.aborted) setError((0, import_observatory.errorWords)(reason));
		});
		return () => leaving.abort();
	}, [
		env,
		name,
		filename
	]);
	return {
		stored,
		error
	};
}
function EditLayout({ env, layout, file }) {
	const { name } = layout;
	const { wrong, leftOut, fit } = sorted(layout.files);
	const files = [
		...wrong,
		...leftOut,
		...fit
	];
	const shown = files.find((item) => item.name === file) ?? files[0];
	const { stored, error: unread } = useStored(env, name, shown?.name);
	const saved = import__given_react$1.useRef(false);
	const { doing, error, load } = useWorkbooks(env);
	const others = files.length - 1;
	const header = {
		crumbs: [layouts, {
			label: name,
			to: `/workbooks/${name}`
		}],
		title: "Change the layout",
		meta: shown ? `On ${shown.name}` : void 0
	};
	const cancel = /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_react_router.Link, {
		...(0, import_observatory.leadsTo)(`/workbooks/${name}`, {
			env,
			file
		}),
		className: (0, import_observatory.buttonVariants)({ variant: "outline" }),
		children: "Cancel"
	});
	const save = (text) => void load(name, () => saveWorkbookLayout({
		env,
		name,
		text
	}), () => {
		saved.current = true;
	});
	if (stored && shown) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(LayoutDraft, {
		env,
		name,
		workbook: stored,
		start: layout.text,
		saved,
		header,
		actions: ({ text, changed, fits }) => /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [cancel, /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ActionButton, {
			operation: "v1_workbook_layout_save",
			disabled: doing !== null || !changed || !fits,
			onClick: () => {
				if (text !== null) save(text);
			},
			children: doing ? "Saving it…" : "Save and load again"
		})] }),
		above: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
			className: "flex flex-col gap-1.5",
			children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Quiet, { children: others > 0 ? `After you save, phlo reads the other ${others === 1 ? "workbook" : `${others} workbooks`} this way too, and says so if ${others === 1 ? "it no longer fits" : "any of them no longer fit"}.` : "After you save, phlo reads new workbooks this way too." }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Notice, {
				tone: "bad",
				children: error
			})]
		})
	});
	return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageHeader, {
		...header,
		actions: cancel
	}), unread ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageBody, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Notice, {
		tone: "bad",
		"data-check": "unread",
		children: unread
	}) }) : shown ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageSkeleton, {}) : /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageBody, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.EmptyState, {
		title: "There is no workbook to show it on",
		children: "Add one first, and come back."
	}) })] });
}
// ../../../phlo-stencil/observatory_ui/form.tsx
/** The workbooks with one layout: which of them fit, what phlo reads in each, and their tables. */
var going = (about, run) => about?.runs.some(({ state }) => state === "running" || state === "waiting") || run !== void 0 && about !== null && !about.runs.some(({ run_id: id }) => id === run);
var isOrAre = (count) => count === 1 ? "is" : "are";
/** How the last load went, when there is something to know about it. */
function News({ env, layout, about, loading }) {
	const stop = about?.stopped_by;
	if (layout.problem) return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.Notice, {
		tone: "bad",
		strip: true,
		className: "border-t-0",
		children: ["This layout has a mistake, so nothing is loaded. ", layout.problem]
	});
	if (loading) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Notice, {
		tone: "info",
		strip: true,
		className: "border-t-0",
		children: "phlo is loading them now. This page changes by itself when it is done."
	});
	const { wrong, leftOut, fit } = sorted(layout.files);
	if (layout.loaded && wrong.length) return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.Notice, {
		tone: "warn",
		strip: true,
		className: "border-t-0",
		children: [
			/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("span", {
				className: "font-medium",
				children: [
					(0, import_observatory.counted)(wrong.length, "workbook"),
					" ",
					wrong.length === 1 ? "does" : "do",
					" not fit, so phlo is waiting."
				]
			}),
			" ",
			fit.length ? "You can load the rest. What does not fit stays on this page until it is corrected." : "The tables stay as they are."
		]
	});
	if (stop) return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.Notice, {
		tone: "bad",
		strip: true,
		className: "border-t-0",
		children: [
			"The last load failed, so the tables are as they were:",
			" ",
			/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_react_router.Link, {
				to: "/runs/$runId",
				params: { runId: stop.run_id },
				search: { env },
				className: "underline",
				children: stop.title
			})
		]
	});
	if (!layout.loaded) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Notice, {
		tone: "info",
		strip: true,
		className: "border-t-0",
		children: "The project has this layout, and nothing loads workbooks with it from here yet. Add one to make its tables."
	});
	if (leftOut.length) return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.Notice, {
		tone: "warn",
		strip: true,
		className: "border-t-0",
		children: [
			/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("span", {
				className: "font-medium",
				children: [
					(0, import_observatory.counted)(leftOut.length, "workbook"),
					" ",
					isOrAre(leftOut.length),
					" not in the tables:"
				]
			}),
			" ",
			(0, import_observatory.listed)(leftOut.map(({ name }) => name))
		]
	});
	return null;
}
function Shown({ env, name, file }) {
	const { value, error } = (0, import_observatory.useRead)([
		"workbook",
		env,
		name,
		file.name,
		file.modified_at
	], () => getWorkbook({
		env,
		name,
		file: file.name
	}), true, { withPage: false });
	const failure = value?.state === "refused" ? value.message : error;
	if (failure) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListPad, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Notice, {
		tone: "bad",
		"data-check": "unread",
		children: failure
	}) });
	return value?.state === "ok" ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(WorkbookLooked, { look: value.data }) : /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageSkeleton, {});
}
/** The tables that the workbooks fill. */
var Tables = ({ env, layout }) => /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListStrip, {
	title: "Tables",
	level: 3,
	children: sorted(layout.files).leftOut.length ? `${(0, import_observatory.counted)(sorted(layout.files).leftOut.length, "workbook")} left out` : null
}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListPad, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Lines, {
	label: "Tables",
	children: layout.tables.map(({ table, asset_id: assetId }) => /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Line, { children: layout.loaded ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_react_router.Link, {
		to: "/assets/$assetId",
		params: { assetId },
		search: { env },
		className: "font-mono text-[12.5px]",
		children: table
	}) : /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
		className: "font-mono text-[12.5px]",
		children: table
	}) }, table))
}) })] });
function TakeBack({ env, layout, onClose }) {
	const navigate = (0, import_react_router.useNavigate)();
	const [busy, setBusy] = import__given_react$1.useState(false);
	const [error, setError] = import__given_react$1.useState(null);
	const { name, tables, files, folder } = layout;
	const take = async () => {
		setBusy(true);
		setError(null);
		try {
			const answer = await takeWorkbooksBack({
				env,
				name
			});
			if (answer.state === "refused") setError(answer.message);
			else {
				(0, import_observatory.readAgain)("workbooks", env);
				await navigate({
					to: "/sources",
					search: {
						env,
						tab: "workbooks"
					}
				});
			}
		} catch (reason) {
			setError((0, import_observatory.errorWords)(reason));
		} finally {
			setBusy(false);
		}
	};
	return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Dialog, {
		open: true,
		onOpenChange: (open) => !open && onClose(),
		children: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.DialogContent, {
			className: "max-w-[440px]",
			children: [
				/* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.DialogHeader, { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.DialogTitle, { children: [
					"Take ",
					name,
					" back?"
				] }), /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.DialogDescription, { children: [
					"phlo removes ",
					(0, import_observatory.listed)(tables.map(({ table }) => table)),
					" and stops loading ",
					folder,
					". The ",
					(0, import_observatory.counted)(files.length, "workbook"),
					" and the layout are kept in inbox/taken-back."
				] })] }),
				error ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.DialogBody, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Notice, {
					tone: "bad",
					children: error
				}) }) : null,
				/* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.DialogFooter, { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Button, {
					variant: "ghost",
					onClick: onClose,
					children: "Cancel"
				}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Button, {
					variant: "destructive",
					disabled: busy,
					onClick: () => void take(),
					children: busy ? "Taking it back…" : "Take it back"
				})] })
			]
		})
	});
}
/** Loads them all. While some do not fit, it takes someone to load without those. */
function LoadButton({ env, layout: { name, problem, files }, work: { doing, load } }) {
	const { wrong, fit } = sorted(files);
	const misfits = wrong.map((file) => file.name);
	const without = wrong.length > 0 && fit.length > 0;
	return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ActionButton, {
		operation: without ? "v1_workbooks_leave_out" : "v1_workbook_load",
		disabled: doing !== null || problem !== null || !fit.length,
		title: without ? `Without ${(0, import_observatory.listed)(misfits)}` : void 0,
		onClick: () => void load(name, without ? () => leaveWorkbooksOut({
			env,
			name,
			files: misfits
		}) : void 0),
		children: doing === "load" ? "Starting…" : without ? `Load the ${fit.length} that ${fit.length === 1 ? "fits" : "fit"}` : "Load now"
	});
}
/** What can be done with all of the workbooks. */
function Actions({ env, layout, file, work, onTakeBack }) {
	const { name, loaded, problem, files } = layout;
	const { doing, load, setError } = work;
	const mayAdd = (0, import_observatory.useActionPermission)("v1_workbook_add");
	const mayChange = (0, import_observatory.useActionPermission)("v1_workbook_layout_save").allowed;
	const mayUndo = (0, import_observatory.useActionPermission)("v1_workbook_layout_undo");
	return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [
		/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PickFile, {
			kind: excel,
			variant: "outline",
			disabled: doing !== null || problem !== null || !mayAdd.allowed,
			title: mayAdd.reason ?? void 0,
			onProblem: setError,
			onPick: (chosen) => void load(name, () => addWorkbook({
				env,
				name,
				file: chosen,
				replace: files.some((item) => item.name === chosen.name)
			})),
			children: doing === "change" ? "Adding it…" : "Add a workbook"
		}),
		files.length && !problem && mayChange ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_react_router.Link, {
			...(0, import_observatory.leadsTo)(`/workbooks/${name}/edit`, {
				env,
				file
			}),
			className: (0, import_observatory.buttonVariants)({ variant: "outline" }),
			children: "Change the layout"
		}) : null,
		loaded ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(LoadButton, {
			env,
			layout,
			work
		}) : null,
		mayUndo.allowed ? /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.DropdownMenu, { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.DropdownMenuTrigger, {
			"aria-label": "More for these workbooks",
			className: (0, import_observatory.buttonVariants)({
				variant: "ghost",
				size: "icon"
			}),
			children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(Ellipsis, {})
		}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.DropdownMenuContent, {
			align: "end",
			children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.DropdownMenuItem, {
				onClick: onTakeBack,
				children: "Take the tables back"
			})
		})] }) : null
	] });
}
function Files({ label, files, picked, now, onPick }) {
	const zone = (0, import_observatory.useTimeZone)();
	return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PickLines, {
		label,
		children: files.map((file) => /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PickLine, {
			mark: file.problems.length ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(TriangleExclamationPoint, {
				className: "size-3.5 text-bad-text",
				"aria-label": "To correct"
			}) : /* @__PURE__ */ (0, import_jsx_runtime.jsx)(Check, {
				className: "size-3.5 text-ok-text",
				"aria-label": "Fits"
			}),
			title: file.name,
			when: (0, import_observatory.moment)(file.modified_at, zone, now),
			picked: file.name === picked,
			onPick: () => onPick(file.name),
			children: file.problems.length ? `${(0, import_observatory.counted)(file.problems.length, "thing")} to correct` : null
		}, file.name))
	});
}
/** What to do first is at the top. */
function grouped(files) {
	const { wrong, leftOut, fit } = sorted(files);
	return [
		{
			title: "To correct",
			files: wrong
		},
		{
			title: "Not in the tables",
			files: leftOut
		},
		{
			title: wrong.length ? "Ready to load" : "In the folder",
			files: fit
		}
	].filter((group) => group.files.length);
}
/** The parts have a title only when there is more than one. */
var Groups = ({ groups, ...props }) => groups.map(({ title, files }) => /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import__given_react$1.Fragment, { children: [groups.length > 1 ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListStrip, {
	title,
	children: files.length
}) : null, /* @__PURE__ */ (0, import_jsx_runtime.jsx)(Files, {
	label: title,
	files,
	...props
})] }, title));
function FileHeader({ env, name, file, busy, picking, onBack, onAside }) {
	return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PickHeader, {
		title: file.name,
		previous: picking.previous,
		next: picking.next,
		onBack,
		actions: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("a", {
			href: workbookFile({
				env,
				name,
				file: file.name
			}),
			download: file.name,
			className: (0, import_observatory.buttonVariants)({
				variant: "outline",
				size: "sm"
			}),
			children: "Download"
		}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ActionButton, {
			operation: "v1_workbook_set_aside",
			variant: "outline",
			size: "sm",
			disabled: busy,
			onClick: onAside,
			children: "Leave it out for good"
		})] }),
		children: file.problems.length ? `${file.left_out ? "It is not in the tables. " : ""}Correct it in Excel and add it again. Left out for good, its file is moved to inbox/taken-back.` : null
	});
}
/** The workbooks of one layout, read again with the page around them. */
function Form({ env, name, search }) {
	const { value, error } = (0, import_observatory.useRead)([
		"workbooks",
		env,
		name
	], async () => ({
		answer: await getWorkbookLayout({
			env,
			name
		}),
		now: (/* @__PURE__ */ new Date()).toISOString()
	}));
	if (!value && !error) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageSkeleton, {});
	if (value?.answer.state === "ok") return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(Workbooks, {
		env,
		layout: value.answer.data,
		now: value.now,
		asked: word(search.file),
		run: word(search.run)
	});
	return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(NoLayout, {
		env,
		answer: value?.answer,
		error
	});
}
function Workbooks({ env, layout, now, asked, run }) {
	const navigate = (0, import_react_router.useNavigate)();
	const [leaving, setLeaving] = import__given_react$1.useState(false);
	const work = useWorkbooks(env);
	const { name, folder, loaded } = layout;
	const groups = grouped(layout.files);
	const files = groups.flatMap((group) => group.files);
	const first = layout.tables[0];
	const about = (0, import_observatory.useRead)([
		"workbook-tables",
		env,
		first?.asset_id
	], () => (0, import_observatory.getTableAbout)({ data: {
		env,
		table: first?.asset_id ?? ""
	} }), loaded && first !== void 0).value;
	const loading = loaded && Boolean(going(about, run));
	(0, import_observatory.useRefresh)(loading ? 3 : 30, work.doing === null);
	const show = (file) => void navigate({
		...(0, import_observatory.leadsTo)(`/workbooks/${name}`, {
			env,
			run,
			file
		}),
		replace: asked !== void 0 && file !== void 0,
		resetScroll: false
	});
	const picking = (0, import_observatory.usePicked)(files, (file) => file.name, asked, show);
	const shown = picking.row;
	const updated = about?.table.updated_at;
	const aside = async (file) => {
		work.setError(null);
		try {
			const answer = await setWorkbookAside({
				env,
				name,
				file
			});
			if (answer.state === "refused") work.setError(answer.message);
			await navigate({
				...(0, import_observatory.leadsTo)(`/workbooks/${name}`, { env }),
				replace: true
			});
			await (0, import_observatory.readAgain)("workbooks", env);
		} catch (reason) {
			work.setError((0, import_observatory.errorWords)(reason));
		}
	};
	return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [
		/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageHeader, {
			crumbs: [layouts],
			title: name,
			meta: layout.problem ? void 0 : `${layoutWords(layout)}${updated ? ` · loaded ${(0, import_observatory.ago)(updated, now)}` : ""}`,
			actions: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(Actions, {
				env,
				layout,
				file: shown?.name,
				work,
				onTakeBack: () => setLeaving(true)
			})
		}),
		/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Notice, {
			tone: "bad",
			strip: true,
			className: "border-t-0",
			children: work.error
		}),
		/* @__PURE__ */ (0, import_jsx_runtime.jsx)(News, {
			env,
			layout,
			about,
			loading
		}),
		/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Split, {
			name: "workbooks",
			side: "slim",
			picked: asked !== void 0 && shown !== void 0,
			list: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [
				/* @__PURE__ */ (0, import_jsx_runtime.jsx)(Groups, {
					groups,
					picked: picking.id,
					now,
					onPick: show
				}),
				/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListPad, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_observatory.Said, { children: [
					files.length ? "New workbooks go in " : "There are none in ",
					/* @__PURE__ */ (0, import_jsx_runtime.jsx)("code", {
						className: "font-mono text-[12.5px]",
						children: folder
					}),
					loaded ? ". phlo looks there every minute, and loads them when all of them fit." : "."
				] }) }),
				layout.tables.length ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(Tables, {
					env,
					layout
				}) : null
			] }),
			detail: shown ? /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(FileHeader, {
				env,
				name,
				file: shown,
				busy: work.doing !== null,
				picking,
				onBack: () => show(void 0),
				onAside: () => void aside(shown.name)
			}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)(Shown, {
				env,
				name,
				file: shown
			}, shown.name)] }) : void 0
		}),
		leaving ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(TakeBack, {
			env,
			layout,
			onClose: () => setLeaving(false)
		}) : null
	] });
}
// ../../../phlo-stencil/observatory_ui/layouts.tsx
/** The layouts of Excel workbooks that the project knows: the Excel tab of Sources. */
var columns = (env) => [
	{
		key: "name",
		head: "Layout",
		heads: true,
		width: "30%",
		cell: ({ name }) => /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_react_router.Link, {
			...(0, import_observatory.leadsTo)(`/workbooks/${name}`, { env }),
			className: import_observatory.rowLinkClass,
			children: name
		})
	},
	{
		key: "state",
		head: "Workbooks",
		width: "22%",
		title: ({ problem }) => problem ?? void 0,
		cell: ({ problem, loaded, workbook_count: workbooks }) => problem ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
			className: "text-bad-text",
			children: "Its file has a mistake"
		}) : loaded ? (0, import_observatory.counted)(workbooks, "workbook") : /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
			className: "text-muted-foreground",
			children: "Not loaded from here"
		})
	},
	{
		key: "about",
		head: "About",
		phone: "line",
		title: ({ description }) => description,
		cell: ({ description }) => description
	}
];
function WorkbookLayouts({ env }) {
	const { value, error } = (0, import_observatory.useRead)(["workbooks", env], () => getWorkbookLayouts(env));
	if (error) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ListPad, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PanelUnavailable, {
		title: "Excel workbooks",
		message: error
	}) });
	if (!value) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageSkeleton, {});
	const { items } = value;
	if (!items.length) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageBody, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.EmptyState, {
		title: "phlo knows no Excel layout yet",
		children: "Show it where the values are in one workbook. It then loads every workbook with the same layout."
	}) });
	return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Pane, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.DataTable, {
		label: "Layouts of Excel workbooks",
		fills: true,
		stacks: true,
		columns: columns(env),
		rows: items,
		rowKey: ({ name }) => name
	}) });
}
// ../../../phlo-stencil/observatory_ui/new.tsx
/** A workbook becomes tables: one that phlo knows the layout of, or a new one to mark. */
function NewWorkbooks({ env }) {
	const { value: known, error: unread } = useOnce(() => getWorkbookLayouts(env));
	const [chosen, setChosen] = import__given_react$1.useState(null);
	const [fresh, setFresh] = import__given_react$1.useState(false);
	const [reading, setReading] = import__given_react$1.useState(false);
	const [error, setError] = import__given_react$1.useState(null);
	const pick = async (file) => {
		setReading(true);
		setError(null);
		try {
			const answer = await lookAtWorkbook({
				env,
				file
			});
			if (answer.state === "refused") setError(answer.message);
			else {
				setFresh(answer.data.layout === null);
				setChosen({
					file,
					look: answer.data
				});
			}
		} catch (reason) {
			setError((0, import_observatory.errorWords)(reason));
		} finally {
			setReading(false);
		}
	};
	const again = () => setChosen(null);
	if (unread) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(NoLayout, {
		env,
		error: unread
	});
	if (!known) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageSkeleton, {});
	if (!chosen) return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageHeader, {
		crumbs: [layouts],
		title: "Choose a workbook"
	}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageBody, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(Choose, {
		reading,
		error,
		onProblem: setError,
		onPick: (file) => void pick(file)
	}) })] });
	if (fresh) return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(Mark, {
		env,
		file: chosen.file,
		taken: known.items.map(({ name }) => name),
		onAgain: again
	});
	return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(Known, {
		env,
		...chosen,
		onAgain: again,
		onFresh: () => setFresh(true)
	});
}
function Choose({ reading, error, onPick, onProblem }) {
	const [over, setOver] = import__given_react$1.useState(false);
	const dropped = (event) => {
		event.preventDefault();
		setOver(false);
		const file = event.dataTransfer.files[0];
		if (!file || reading) return;
		const problem = (0, import_observatory.fileProblem)(file, excel);
		onProblem(problem);
		if (!problem) onPick(file);
	};
	return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [
		/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageTitle, {
			title: "Load a form that people fill in with Excel",
			children: "Show phlo where the values are in one workbook. It then reads every workbook with the same layout."
		}),
		/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
			role: "group",
			"aria-label": "Choose a workbook",
			onDragOver: (event) => {
				event.preventDefault();
				setOver(true);
			},
			onDragLeave: () => setOver(false),
			onDrop: dropped,
			className: (0, import_observatory.cn)("flex flex-col items-center gap-3 rounded-xl border border-dashed px-4 py-10 text-center", over ? "border-primary bg-primary-soft" : "border-border-strong"),
			children: [
				/* @__PURE__ */ (0, import_jsx_runtime.jsx)(FileSpreadsheet, {
					className: "size-6 text-muted-foreground",
					"aria-hidden": true
				}),
				/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PickFile, {
					kind: excel,
					disabled: reading,
					onProblem,
					onPick,
					children: reading ? "Reading it…" : "Choose a workbook"
				}),
				/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Quiet, { children: "Or drop one here. An .xlsx or .xlsm file of up to 10 MB. Nothing is saved yet." })
			]
		}),
		/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Notice, {
			tone: "bad",
			children: error
		}),
		/* @__PURE__ */ (0, import_jsx_runtime.jsx)("div", {
			className: "text-[13px]",
			children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.InOrder, { items: [
				{
					title: "phlo marks what it recognises",
					more: "You correct the names on the sheet, and mark what it missed."
				},
				{
					title: "phlo makes a table of the single values",
					more: "It has one row for each workbook. Each table on the sheet becomes a table of its own."
				},
				{
					title: "You put more workbooks in the same folder",
					more: "One that has something missing loads nothing until it is corrected, and phlo shows where."
				}
			] })
		})
	] });
}
/** A workbook that one of the project's layouts reads. */
function Known({ env, file, look, onAgain, onFresh }) {
	const { doing, error, load } = useWorkbooks(env);
	const { problems } = look;
	const name = look.layout ?? "";
	return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [
		/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.PageHeader, {
			crumbs: [layouts],
			title: file.name,
			actions: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [
				/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Button, {
					variant: "outline",
					onClick: onAgain,
					children: "Choose another"
				}),
				/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Button, {
					variant: problems.length ? "default" : "outline",
					onClick: onFresh,
					children: "Mark it as a new layout"
				}),
				problems.length ? null : /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ActionButton, {
					operation: "v1_workbook_add",
					disabled: doing !== null,
					onClick: () => void load(name, () => addWorkbook({
						env,
						name,
						file,
						replace: false
					})),
					children: doing ? "Loading it…" : "Add and load it"
				})
			] })
		}),
		/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Notice, {
			tone: "bad",
			strip: true,
			className: "border-t-0",
			children: error
		}),
		/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Notice, {
			tone: problems.length ? "warn" : "ok",
			strip: true,
			className: "border-t-0",
			children: problems.length ? `This looks like a workbook for ${name}, but it does not fit. Correct it in Excel and choose it again, or show phlo that its layout is another one.` : `phlo knows this layout. It goes with the other workbooks for ${name}.`
		}),
		/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Pane, { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)(WorkbookLooked, { look }) })
	] });
}
var doingWords = {
	change: "Making the tables…",
	load: "Starting the load…"
};
/** A layout that phlo does not know yet. */
function Mark({ env, file, taken, onAgain }) {
	const [name, setName] = import__given_react$1.useState(() => layoutName(file.name));
	const saved = import__given_react$1.useRef(false);
	const { doing, error, setError, load } = useWorkbooks(env);
	const wrongName = layoutNameProblem(name, taken);
	const make = (text) => void load(name, () => createWorkbookLayout({
		env,
		name,
		file,
		text
	}), () => {
		saved.current = true;
	});
	return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(LayoutDraft, {
		env,
		name: wrongName ? layoutName(file.name) : name,
		workbook: file,
		saved,
		header: {
			crumbs: [layouts],
			title: file.name
		},
		actions: ({ text, fits, tables }) => /* @__PURE__ */ (0, import_jsx_runtime.jsxs)(import_jsx_runtime.Fragment, { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Button, {
			variant: "outline",
			disabled: doing !== null,
			onClick: onAgain,
			children: "Choose another"
		}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.ActionButton, {
			operation: "v1_workbook_layout_create",
			disabled: doing !== null || wrongName !== null || !fits,
			onClick: () => {
				if (text !== null) make(text);
			},
			children: doing ? doingWords[doing] : tables ? `Make ${(0, import_observatory.counted)(tables, "table")}` : "Make the tables"
		})] }),
		above: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
			className: "flex flex-col gap-1.5",
			children: [
				/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("label", {
					className: "flex items-center gap-3",
					children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
						className: "shrink-0 text-muted-foreground",
						children: "Call this form"
					}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Input, {
						value: name,
						className: "min-w-0 flex-1 font-mono",
						"aria-invalid": wrongName !== null,
						"aria-describedby": "layout-name-help",
						disabled: doing !== null,
						autoComplete: "off",
						spellCheck: false,
						onChange: (event) => {
							setError(null);
							setName(event.target.value);
						}
					})]
				}),
				wrongName || doing ? /* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Quiet, {
					id: "layout-name-help",
					children: wrongName ?? "This takes a few seconds the first time."
				}) : null,
				/* @__PURE__ */ (0, import_jsx_runtime.jsx)(import_observatory.Notice, {
					tone: "bad",
					children: error
				})
			]
		})
	});
}
// ../../../phlo-stencil/observatory_ui/pages.tsx
/** What phlo-stencil adds to Observatory: the pages below /workbooks, and the Excel tab. */
/** One layout at `/workbooks/<name>`, and changing it at `/workbooks/<name>/edit`. */
function WorkbookPage({ env, path, search }) {
	const [, name, part, ...more] = path.split("/");
	if (!name || more.length || part && part !== "edit") return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(NoLayout, { env });
	return /* @__PURE__ */ (0, import_jsx_runtime.jsx)(part ? Edit : Form, {
		env,
		name,
		search
	}, name);
}
export { NewWorkbooks, WorkbookLayouts, WorkbookPage };
