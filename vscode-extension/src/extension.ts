import * as vscode from 'vscode';

const api = 'http://127.0.0.1:3333';

export function activate(context: vscode.ExtensionContext): void {
  context.subscriptions.push(vscode.commands.registerCommand('graph.peek', async () => {
    const editor = vscode.window.activeTextEditor;
    if (!editor) { return; }
    const range = editor.document.getWordRangeAtPosition(editor.selection.active);
    const word = range ? editor.document.getText(range) : '';
    if (word) { await search(word); }
  }));
  context.subscriptions.push(vscode.commands.registerCommand('graph.nlQuery', async () => {
    const query = await vscode.window.showInputBox({ prompt: 'Ask the local code graph' });
    if (query) { await search(query); }
  }));
}

async function search(query: string): Promise<void> {
  try {
    const response = await fetch(`${api}/query/nl`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ q: query }) });
    if (!response.ok) { throw new Error(await response.text()); }
    const data = await response.json() as { results: Array<{ node_id: string; score: number; jump_to: { file: string; line: number } }> };
    const picked = await vscode.window.showQuickPick(data.results.map(result => ({ label: result.node_id, description: `score ${result.score}`, result })));
    const root = vscode.workspace.workspaceFolders?.[0];
    if (picked && root && picked.result.jump_to.file) {
      const document = await vscode.workspace.openTextDocument(vscode.Uri.joinPath(root.uri, picked.result.jump_to.file));
      const editor = await vscode.window.showTextDocument(document);
      const line = Math.max(picked.result.jump_to.line - 1, 0);
      editor.revealRange(new vscode.Range(line, 0, line, 0));
    }
  } catch (error) {
    vscode.window.showErrorMessage(`Graph API unavailable: ${String(error)}`);
  }
}

export function deactivate(): void {}
