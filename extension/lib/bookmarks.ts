import { browser } from 'wxt/browser';

/** 浏览器里的一个文件夹，连同它在整棵树里的位置与子树规模。 */
export type BrowserFolder = {
  id: string;
  title: string;
  /** 含根容器名，如「其他书签 / 工具 / 脚本」 */
  path: string;
  /** 顶层文件夹为 1，往下递增 */
  depth: number;
  /** 顶层文件夹为空串，其余为上一级 id */
  parentId: string;
  /** 子树里的书签条数（不含分隔线） */
  marks: number;
  /** 子树里的文件夹个数（不含自己） */
  folders: number;
  /** 虚拟行：某个根目录上没归文件夹的书签，不是浏览器里真实存在的文件夹 */
  loose?: boolean;
};

/** 虚拟「待分类」行的 id 前缀，后缀是它所属的浏览器根容器 id。 */
export const LOOSE_PREFIX = 'loose:';

export const isLooseId = (id: string) => id.startsWith(LOOSE_PREFIX);

/** Chrome / Edge 与 Firefox 的根容器用的不是一套 id，统一换成中文名。 */
const ROOT_LABELS: Record<string, string> = {
  // Chrome / Edge
  '1': '收藏夹栏',
  '2': '其他收藏夹',
  '3': '移动端书签',
  // Firefox
  toolbar_____: '收藏夹栏',
  menu________: '书签菜单',
  unfiled_____: '其他收藏夹',
  mobile______: '移动端书签',
};

export const rootLabel = (root: { id: string; title?: string }) =>
  ROOT_LABELS[root.id] || root.title || '书签根目录';

export function subtreeStats(node: any): { marks: number; folders: number } {
  let marks = 0;
  let folders = 0;
  const walk = (n: any) => {
    for (const c of n?.children || []) {
      if (c.url) marks++;
      else {
        folders++;
        walk(c);
      }
    }
  };
  walk(node);
  return { marks, folders };
}

/**
 * 列出可删除的文件夹（浏览器根容器之下的所有层级）。
 * 树顶 "0" 的孩子是书签栏 / 其他书签 / 书签菜单 / 移动端这些固定根，本身不可删，
 * 也不列入；每个根上直接挂着的书签单独合成一行「待分类」。
 */
export async function listBrowserFolders(): Promise<BrowserFolder[]> {
  const tree = await browser.bookmarks.getTree();
  const looseRows: BrowserFolder[] = [];
  const folderRows: BrowserFolder[] = [];

  const walk = (node: any, base: string[], depth: number) => {
    for (const child of node?.children || []) {
      if (!child || child.url) continue;
      const title = child.title || '未命名文件夹';
      const path = [...base, title];
      const st = subtreeStats(child);
      folderRows.push({
        id: child.id,
        title,
        path: path.join(' / '),
        depth,
        parentId: depth === 1 ? '' : node.id,
        marks: st.marks,
        folders: st.folders,
      });
      walk(child, path, depth + 1);
    }
  };

  for (const root of tree[0]?.children || []) {
    const label = rootLabel(root);
    let loose = 0;
    for (const c of root.children || []) if (c.url) loose++;
    if (loose) {
      looseRows.push({
        id: `${LOOSE_PREFIX}${root.id}`,
        title: `${label} · 待分类`,
        path: `${label} / 待分类`,
        depth: 1,
        parentId: '',
        marks: loose,
        folders: 0,
        loose: true,
      });
    }
    walk(root, [label], 1);
  }

  // 待分类行置顶，后面才是各根下的真实文件夹
  return [...looseRows, ...folderRows];
}

/** 删除前算一次子树规模，用于任务栏里的「删掉多少条」。 */
export async function countSubtree(id: string) {
  const [node] = await browser.bookmarks.getSubTree(id);
  return subtreeStats(node);
}
