import Editor, { loader } from "@monaco-editor/react";
// Only the core and JSON support. The package root would add every other language.
import * as monaco from "monaco-editor/editor";
import EditorWorker from "monaco-editor/editor/editor.worker?worker";
import "monaco-editor/features/register.all";
import "monaco-editor/language/json/monaco.contribution";
import JsonWorker from "monaco-editor/language/json/json.worker?worker";
import { useThemeMode } from "../theme";

// By default the wrapper loads Monaco from a CDN. Use the bundled copy, so it works offline.
self.MonacoEnvironment = { getWorker: (_, label) => (label === "json" ? new JsonWorker() : new EditorWorker()) };
loader.config({ monaco: monaco as never });

export default function JsonEditor({ value, onChange }: { value: string; onChange: (text: string) => void }) {
  const mode = useThemeMode((state) => state.mode);
  return (
    <Editor
      height={260}
      language="json"
      theme={mode === "dark" ? "vs-dark" : "light"}
      value={value}
      onChange={(text) => onChange(text ?? "")}
      options={{ minimap: { enabled: false }, scrollBeyondLastLine: false, tabSize: 2, ariaLabel: "Parameters as JSON" }}
    />
  );
}
