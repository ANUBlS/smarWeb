/* Classes.pas / Graphics.pas emulation: TStrings, TList, collections, fonts, canvas. */
import { TObject, PasException, Ref, routine } from '../core';
import { registerBuiltin } from '../env';
import { num, str } from '../pascal';
import { invalidate } from '../ui';
import { colorValue } from './colors';
import { binIni } from '../binfiles';

/** Indexed property value (`Items[i]`, `Values['x']`, `Cells[c, r]`). */
export class Indexed extends TObject {
  constructor(private getter: (idx: unknown[]) => unknown, private setter?: (idx: unknown[], v: unknown) => void) {
    super();
  }
  pindex(idx: unknown[]) { return this.getter(idx); }
  pindexSet(idx: unknown[], v: unknown) { this.setter?.(idx, v); }
}

/* ------------------------------------------------------------------ TStrings */

/** Bytes → text: UTF-8 (with or without a mark), else the Windows Cyrillic page the bank's old files use. */
export function decodeText(b: Uint8Array): string {
  if (b[0] === 0xff && b[1] === 0xfe) return new TextDecoder('utf-16le').decode(b);
  try { return new TextDecoder('utf-8', { fatal: true }).decode(b); } catch { return new TextDecoder('windows-1251').decode(b); }
}
export class TStrings extends TObject {
  static aliases = ['TStringList'];
  protected items: { s: string; o: unknown }[] = [];
  onChange?: () => void;
  Sorted = false;
  Duplicates: string = 'dupaccept';
  CaseSensitive = false;
  Delimiter = ',';
  QuoteChar = '"';
  NameValueSeparator = '=';
  StrictDelimiter = false;
  OnChange: unknown = null;
  private updating = 0;

  constructor(lines?: string[]) {
    super();
    this.__className = 'TStringList';
    if (lines) this.items = lines.map((s) => ({ s, o: null }));
  }

  Create() { /* constructor */ }

  protected changed() {
    if (this.updating) return;
    this.onChange?.();
    invalidate();
  }

  /* default indexed property: Strings[] */
  pindex(idx: unknown[]) { return this.Get(num(idx[0])); }
  pindexSet(idx: unknown[], v: unknown) { this.Put(num(idx[0]), str(v)); }
  piter() { return this.items.map((x) => x.s); }

  Get(i: number) {
    if (i < 0 || i >= this.items.length) throw new PasException('EStringListError', `List index out of bounds (${i})`, ['exception']);
    return this.items[i].s;
  }
  Put(i: number, s: string) { if (this.items[i]) { this.items[i].s = s; this.changed(); } }

  get Count() { return this.items.length; }
  get Capacity() { return this.items.length; }
  set Capacity(_v: number) { /* ignore */ }
  get Strings() { return new Indexed((i) => this.Get(num(i[0])), (i, v) => this.Put(num(i[0]), str(v))); }
  get Objects() {
    return new Indexed((i) => this.items[num(i[0])]?.o ?? null, (i, v) => {
      const it = this.items[num(i[0])]; if (it) it.o = v;
    });
  }
  get Names() { return new Indexed((i) => this.namePart(this.items[num(i[0])]?.s ?? '')); }
  get ValueFromIndex() {
    return new Indexed((i) => this.valuePart(this.items[num(i[0])]?.s ?? ''), (i, v) => {
      const it = this.items[num(i[0])]; if (it) { it.s = this.namePart(it.s) + this.NameValueSeparator + str(v); this.changed(); }
    });
  }
  get Values() {
    return new Indexed((i) => {
      const k = this.IndexOfName(str(i[0]));
      return k < 0 ? '' : this.valuePart(this.items[k].s);
    }, (i, v) => {
      const name = str(i[0]);
      const k = this.IndexOfName(name);
      if (str(v) === '') { if (k >= 0) this.Delete(k); return; }
      if (k >= 0) this.items[k].s = name + this.NameValueSeparator + str(v);
      else this.items.push({ s: name + this.NameValueSeparator + str(v), o: null });
      this.changed();
    });
  }
  private namePart(s: string) { const p = s.indexOf(this.NameValueSeparator); return p < 0 ? '' : s.slice(0, p); }
  private valuePart(s: string) { const p = s.indexOf(this.NameValueSeparator); return p < 0 ? '' : s.slice(p + 1); }

  get Text() { return this.items.map((x) => x.s + '\r\n').join(''); }
  set Text(v: string) {
    this.items = str(v).replace(/\r\n$/, '').replace(/\n$/, '').split(/\r?\n/).filter((x, i, a) => !(a.length === 1 && x === '')).map((s) => ({ s, o: null }));
    this.changed();
  }
  get CommaText() {
    return this.items.map((x) => (/[\s,"]/.test(x.s) ? '"' + x.s.replace(/"/g, '""') + '"' : x.s)).join(',');
  }
  set CommaText(v: string) { this.setDelimited(str(v), ',', true); }
  get DelimitedText() {
    return this.items.map((x) => (this.StrictDelimiter || !/[\s"]/.test(x.s) ? x.s : this.QuoteChar + x.s + this.QuoteChar)).join(this.Delimiter);
  }
  set DelimitedText(v: string) { this.setDelimited(str(v), this.Delimiter, !this.StrictDelimiter); }
  private setDelimited(v: string, d: string, spaceSplits: boolean) {
    const out: string[] = [];
    let cur = '';
    let q = false;
    for (let i = 0; i < v.length; i++) {
      const c = v[i];
      if (q) {
        if (c === '"' && v[i + 1] === '"') { cur += '"'; i++; } else if (c === '"') q = false; else cur += c;
      } else if (c === '"') q = true;
      else if (c === d || (spaceSplits && c === ' ')) { out.push(cur); cur = ''; }
      else cur += c;
    }
    if (cur !== '' || v.endsWith(d)) out.push(cur);
    this.items = out.map((s) => ({ s, o: null }));
    this.changed();
  }

  Add(s: unknown) {
    const v = str(s);
    if (this.Sorted) {
      if (this.Duplicates === 'dupignore' && this.IndexOf(v) >= 0) return this.IndexOf(v);
      let i = 0;
      while (i < this.items.length && this.cmp(this.items[i].s, v) <= 0) i++;
      this.items.splice(i, 0, { s: v, o: null });
      this.changed();
      return i;
    }
    this.items.push({ s: v, o: null });
    this.changed();
    return this.items.length - 1;
  }
  AddObject(s: unknown, o: unknown) { const i = this.Add(s); this.items[i].o = o; return i; }
  AddPair(n: unknown, v: unknown) { this.Add(str(n) + this.NameValueSeparator + str(v)); return this; }
  Append(s: unknown) { this.Add(s); }
  Insert(i: number, s: unknown) { this.items.splice(num(i), 0, { s: str(s), o: null }); this.changed(); }
  InsertObject(i: number, s: unknown, o: unknown) { this.items.splice(num(i), 0, { s: str(s), o }); this.changed(); }
  Delete(i: number) { this.items.splice(num(i), 1); this.changed(); }
  Clear() { this.items = []; this.changed(); }
  Exchange(a: number, b: number) { const t = this.items[a]; this.items[a] = this.items[b]; this.items[b] = t; this.changed(); }
  Move(a: number, b: number) { const [x] = this.items.splice(a, 1); this.items.splice(b, 0, x); this.changed(); }
  private cmp(a: string, b: string) {
    return this.CaseSensitive ? (a < b ? -1 : a > b ? 1 : 0) : a.toLowerCase().localeCompare(b.toLowerCase());
  }
  IndexOf(s: unknown) {
    const v = str(s);
    return this.items.findIndex((x) => (this.CaseSensitive ? x.s === v : x.s.toLowerCase() === v.toLowerCase()));
  }
  IndexOfName(n: unknown) {
    const v = str(n).toLowerCase();
    return this.items.findIndex((x) => this.namePart(x.s).toLowerCase() === v);
  }
  IndexOfObject(o: unknown) { return this.items.findIndex((x) => x.o === o); }
  async Find(s: unknown, r: Ref) { const i = this.IndexOf(s); await r.set(i < 0 ? 0 : i); return i >= 0; }
  Sort() { this.items.sort((a, b) => this.cmp(a.s, b.s)); this.changed(); }
  CustomSort() { this.Sort(); }
  Assign(src: unknown) {
    if (src instanceof TStrings) this.items = src.items.map((x) => ({ ...x }));
    else if (Array.isArray(src)) this.items = src.map((s) => ({ s: str(s), o: null }));
    this.changed();
  }
  AddStrings(src: unknown) {
    if (src instanceof TStrings) this.items.push(...src.items.map((x) => ({ ...x })));
    this.changed();
  }
  BeginUpdate() { this.updating++; }
  EndUpdate() { if (--this.updating <= 0) { this.updating = 0; this.changed(); } }
  LoadFromFile() { /* no file system in the browser */ }
  SaveToFile(name: unknown) { downloadText(str(name), this.Text); }
  LoadFromStream(from: unknown) { if (from instanceof TStream) this.Text = decodeText(from.rest()); }
  SaveToStream(to: unknown) { if (to instanceof TStream) to.put(new TextEncoder().encode(this.Text)); }
  Equals(o: unknown) { return o instanceof TStrings && o.Text === this.Text; }
  GetText() { return this.Text; }
  SetText(v: unknown) { this.Text = str(v); }
  ToStringArray() { return this.items.map((x) => x.s); }
  list() { return this.items.map((x) => x.s); }
}
export class TStringList extends TStrings {}
registerBuiltin('TStrings', TStrings);
registerBuiltin('TStringList', TStringList);
registerBuiltin('TWideStrings', TStrings);
registerBuiltin('TWideStringList', TStringList);

export function downloadText(name: string, text: string) {
  try {
    const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name.replace(/^.*[\\/]/, '') || 'export.txt';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  } catch { /* ignore */ }
}

/* ------------------------------------------------------------------ TList */

export class TList extends TObject {
  protected arr: unknown[] = [];
  OwnsObjects = true;
  Create() { /* */ }
  pindex(idx: unknown[]) { return this.arr[num(idx[0])]; }
  pindexSet(idx: unknown[], v: unknown) { this.arr[num(idx[0])] = v; }
  piter() { return [...this.arr]; }
  get Count() { return this.arr.length; }
  set Count(n: number) { this.arr.length = num(n); }
  get Items() { return new Indexed((i) => this.arr[num(i[0])], (i, v) => { this.arr[num(i[0])] = v; }); }
  get First() { return this.arr[0]; }
  get Last() { return this.arr[this.arr.length - 1]; }
  Add(o: unknown) { this.arr.push(o); return this.arr.length - 1; }
  Insert(i: number, o: unknown) { this.arr.splice(num(i), 0, o); }
  Delete(i: number) { this.arr.splice(num(i), 1); }
  Remove(o: unknown) { const i = this.arr.indexOf(o); if (i >= 0) this.arr.splice(i, 1); return i; }
  Extract(o: unknown) { this.Remove(o); return o; }
  IndexOf(o: unknown) { return this.arr.indexOf(o); }
  Clear() { this.arr = []; }
  Exchange(a: number, b: number) { const t = this.arr[a]; this.arr[a] = this.arr[b]; this.arr[b] = t; }
  Pack() { this.arr = this.arr.filter((x) => x != null); }
  Sort(cmp?: (a: unknown, b: unknown) => number) { if (typeof cmp === 'function') this.arr.sort(cmp as any); }
}
registerBuiltin('TList', TList);
registerBuiltin('TObjectList', class TObjectList extends TList {});
registerBuiltin('TComponentList', class TComponentList extends TList {});
registerBuiltin('TInterfaceList', class TInterfaceList extends TList {});
registerBuiltin('TThreadList', class TThreadList extends TList { LockList() { return this; } UnlockList() { /* */ } });

/* ------------------------------------------------------------------ collections */

export class TCollectionItem extends TObject {
  Collection: TCollection | null = null;
  get Index() { return this.Collection ? this.Collection.indexOf(this) : -1; }
  [k: string]: unknown;
}

export class TCollection extends TObject {
  protected arr: TCollectionItem[] = [];
  constructor(private itemFactory: () => TCollectionItem = () => new TCollectionItem()) { super(); }
  pindex(idx: unknown[]) { return this.arr[num(idx[0])]; }
  piter() { return [...this.arr]; }
  get Count() { return this.arr.length; }
  get Items() { return new Indexed((i) => this.arr[num(i[0])]); }
  Add() { const it = this.itemFactory(); it.Collection = this; this.arr.push(it); invalidate(); return it; }
  Insert(i: number) { const it = this.itemFactory(); it.Collection = this; this.arr.splice(num(i), 0, it); invalidate(); return it; }
  Delete(i: number) { this.arr.splice(num(i), 1); invalidate(); }
  Clear() { this.arr = []; invalidate(); }
  BeginUpdate() { /* */ }
  EndUpdate() { invalidate(); }
  indexOf(it: TCollectionItem) { return this.arr.indexOf(it); }
  all() { return this.arr; }
  push(it: TCollectionItem) { it.Collection = this; this.arr.push(it); }
}
registerBuiltin('TCollection', TCollection);

/* ------------------------------------------------------------------ graphics */

export class TFont extends TObject {
  Name = '';
  Size = 8;
  Height = -11;
  Color: number = -2147483640;
  Style: string[] = [];
  Charset = 'default_charset';
  Pitch = 'fpdefault';
  onChange?: () => void;
  private _c = 0;
  constructor(init?: Record<string, unknown>) {
    super();
    if (init) this.assignDfm(init);
  }
  assignDfm(p: Record<string, unknown>) {
    if ('Font.Name' in p) this.Name = String(p['Font.Name']);
    if ('Font.Height' in p) { this.Height = Number(p['Font.Height']); this.Size = Math.round(Math.abs(this.Height) * 72 / 96); }
    if ('Font.Size' in p) this.Size = Number(p['Font.Size']);
    if ('Font.Color' in p) this.Color = colorValue(p['Font.Color']);
    if ('Font.Style' in p) this.Style = ((p['Font.Style'] as string[]) ?? []).map((s) => s.toLowerCase());
  }
  Assign(f: unknown) {
    if (f instanceof TFont) { this.Name = f.Name; this.Size = f.Size; this.Color = f.Color; this.Style = [...f.Style]; this.changed(); }
  }
  changed() { this._c++; this.onChange?.(); invalidate(); }
  override pset(l: string, v: unknown) {
    const r = super.pset(l, l === 'style' ? (Array.isArray(v) ? v : []).map((x) => String(x).toLowerCase()) : v);
    this.changed();
    return r;
  }
}
registerBuiltin('TFont', TFont);

export class TBrush extends TObject { Color: number = -2147483643; Style = 'bssolid'; Bitmap = null; }
export class TPen extends TObject { Color = 0; Width = 1; Style = 'pssolid'; Mode = 'pmcopy'; }
registerBuiltin('TBrush', TBrush);
registerBuiltin('TPen', TPen);

/** Canvas: drawing calls are recorded so grids can apply colours chosen in OnDrawColumnCell. */
export class TCanvas extends TObject {
  Font = new TFont();
  Brush = new TBrush();
  Pen = new TPen();
  Handle = 0;
  CopyMode = 0;
  TextFlags = 0;
  ops = 0;
  FillRect() { this.ops++; }
  TextOut() { this.ops++; }
  TextRect() { this.ops++; }
  Rectangle() { this.ops++; }
  Ellipse() { this.ops++; }
  MoveTo() { this.ops++; }
  LineTo() { this.ops++; }
  Draw() { this.ops++; }
  StretchDraw() { this.ops++; }
  FrameRect() { this.ops++; }
  Polygon() { this.ops++; }
  RoundRect() { this.ops++; }
  CopyRect() { this.ops++; }
  TextWidth(s: unknown) { return str(s).length * 7; }
  TextHeight() { return 13; }
  Lock() { /* */ }
  Unlock() { /* */ }
  Refresh() { /* */ }
}
registerBuiltin('TCanvas', TCanvas);

/**
 * Graphics hold real image data (a Blob) so pictures can travel between files the user picked,
 * files the code writes (Picture.SaveToFile(Path)), TDBImage and BLOB fields. Drawing on a
 * graphic's Canvas is not emulated.
 */
export class TGraphic extends TObject {
  Width = 0; Height = 0; Transparent = false;
  Canvas = new TCanvas();
  data: Blob | null = null;
  get Empty() { return !this.data; }
  Create() { /* */ }
  protected async setData(b: Blob | null) {
    this.data = b;
    this.Width = 0; this.Height = 0;
    if (b && typeof createImageBitmap === 'function') {
      try { const bm = await createImageBitmap(b); this.Width = bm.width; this.Height = bm.height; bm.close(); } catch { /* not an image the browser decodes */ }
    }
  }
  /** Image data from code (ImageList.GetIcon / GetBitmap). */
  async loadBlob(b: Blob | null) { await this.setData(b); invalidate(); this.owner?.notify(); }
  /** The picture this graphic belongs to (Picture.Icon / Picture.Bitmap). */
  owner: { notify(): void } | null = null;
  async LoadFromFile(name: unknown) {
    const { readFile } = await import('../files');
    const b = readFile(name);
    if (!b) throw new PasException('EFOpenError', `Cannot open file "${str(name)}". The system cannot find the file specified`, ['estreamerror', 'exception']);
    await this.setData(b);
  }
  /** The bytes this graphic class writes (a TJPEGImage writes JPEG). */
  async encoded(): Promise<Blob | null> { return this.data; }
  async SaveToFile(name: unknown) {
    const b = await this.encoded();
    if (!b) return;
    const { writeFile } = await import('../files');
    writeFile(name, b);
  }
  LoadFromStream() { /* */ }
  SaveToStream() { /* */ }
  async Assign(src: unknown) {
    if (src instanceof TPicture) await this.setData(src.Graphic?.data ?? null);
    else if (src instanceof TGraphic) await this.setData(src.data);
    else if (src == null) await this.setData(null);
  }
  /** Object URL for <img>, kept while the data does not change. */
  private _url: string | null = null;
  private _urlOf: Blob | null = null;
  get url() {
    if (this._urlOf !== this.data) {
      if (this._url) URL.revokeObjectURL(this._url);
      this._url = this.data ? URL.createObjectURL(this.data) : null;
      this._urlOf = this.data;
    }
    return this._url;
  }
}
registerBuiltin('TGraphic', TGraphic);
export class TBitmap extends TGraphic { PixelFormat = 'pf24bit'; TransparentColor = 0; Handle = 0; }
registerBuiltin('TBitmap', TBitmap);
export class TJPEGImage extends TGraphic {
  CompressionQuality = 90;
  Grayscale = false;
  override async encoded(): Promise<Blob | null> {
    if (!this.data || this.data.type === 'image/jpeg') return this.data;
    // Jpg.Assign(Bmp); Jpg.SaveToFile(…): re-encode as JPEG, as Delphi's TJPEGImage does
    try {
      const bm = await createImageBitmap(this.data);
      const cv = document.createElement('canvas');
      cv.width = bm.width; cv.height = bm.height;
      const ctx = cv.getContext('2d')!;
      ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, cv.width, cv.height);
      ctx.drawImage(bm, 0, 0); bm.close();
      const q = Math.min(100, Math.max(1, Number(this.CompressionQuality) || 90)) / 100;
      return await new Promise<Blob | null>((res) => cv.toBlob((b) => res(b), 'image/jpeg', q));
    } catch { return this.data; }
  }
}
registerBuiltin('TJPEGImage', TJPEGImage);
registerBuiltin('TIcon', class TIcon extends TGraphic { Handle = 0; });
registerBuiltin('TMetafile', class TMetafile extends TGraphic {});
registerBuiltin('TPngImage', class TPngImage extends TGraphic {});
registerBuiltin('TPNGObject', class TPNGObject extends TGraphic {});
registerBuiltin('TGIFImage', class TGIFImage extends TGraphic {});

export class TPicture extends TObject {
  Graphic: TGraphic | null = null;
  /** Notified when the picture changes (TDBImage marks its field as modified). */
  onChange: (() => void) | null = null;
  get Bitmap() { if (!(this.Graphic instanceof TBitmap)) { this.Graphic = new TBitmap(); this.Graphic.owner = this; } return this.Graphic; }
  set Bitmap(v: TGraphic) { this.Graphic = v ?? null; this.changed(); }
  get Icon() { if (!this.Graphic) { this.Graphic = new TGraphic(); this.Graphic.owner = this; } return this.Graphic; }
  set Icon(v: TGraphic) { this.Graphic = v ?? null; this.changed(); }
  get Jpeg() { return this.Graphic; }
  get Width() { return this.Graphic?.Width ?? 0; }
  get Height() { return this.Graphic?.Height ?? 0; }
  get url() { return this.Graphic?.url ?? null; }
  async LoadFromFile(name: unknown) {
    const { readFile } = await import('../files');
    if (!readFile(name)) {
      // pictures shipped with the desktop installation (..\\Bin\\Photo\\blank.jpg) do not exist here: an empty picture
      this.Graphic = null;
      this.changed();
      return;
    }
    const g = /\.jpe?g$/i.test(str(name)) ? new TJPEGImage() : new TGraphic();
    await g.LoadFromFile(name);
    this.Graphic = g;
    this.changed();
  }
  async SaveToFile(name: unknown) { if (this.Graphic) await this.Graphic.SaveToFile(name); }
  async Assign(p: unknown) {
    if (p instanceof TPicture) { this.Graphic = p.Graphic; }
    else if (p instanceof TGraphic) { this.Graphic = p; }
    else if (p == null) { this.Graphic = null; }
    this.changed();
  }
  setBlob(b: Blob | null) { const g = new TGraphic(); g.data = b; this.Graphic = b ? g : null; }
  private changed() { invalidate(); this.onChange?.(); }
  notify() { this.changed(); }
}
registerBuiltin('TPicture', TPicture);

export class TStream extends TObject {
  Position = 0;
  protected data: Uint8Array = new Uint8Array(0);
  get Size() { return this.data.length; }
  set Size(v: unknown) { const n = new Uint8Array(Math.max(0, num(v))); n.set(this.data.subarray(0, n.length)); this.data = n; }
  Create(..._a: unknown[]) { /* */ }
  /** The contents, for the runtime (HTTP bodies, XML documents, string lists). */
  bytes() { return this.data; }
  /** Written at Position, which moves to the end of it, as TStream.Write does. */
  put(b: Uint8Array) {
    const end = this.Position + b.length;
    if (end > this.data.length) this.Size = end;
    this.data.set(b, this.Position);
    this.Position = end;
  }
  /** From Position to the end. */
  rest() { const b = this.data.subarray(this.Position); this.Position = this.data.length; return b; }
  Write() { return 0; }
  Read() { return 0; }
  Seek(offset: unknown = 0, origin: unknown = 0) {
    const o = typeof origin === 'string' ? { sofrombeginning: 0, sobeginning: 0, sofromcurrent: 1, socurrent: 1, sofromend: 2, soend: 2 }[origin.toLowerCase()] ?? 0 : num(origin);
    this.Position = Math.max(0, num(offset) + (o === 1 ? this.Position : o === 2 ? this.data.length : 0));
    return this.Position;
  }
  async SaveToFile(name: unknown) {
    const { writeFile } = await import('../files');
    writeFile(name, new Blob([this.data as BlobPart]));
  }
  async LoadFromFile(name: unknown) {
    const { readFile } = await import('../files');
    const b = readFile(name);
    if (b) { this.data = new Uint8Array(await b.arrayBuffer()); this.Position = 0; }
  }
  SaveToStream(to: unknown) { if (to instanceof TStream) to.put(this.data); }
  LoadFromStream(from: unknown) { if (from instanceof TStream) { this.data = from.bytes().slice(); this.Position = 0; } }
  Clear() { this.data = new Uint8Array(0); this.Position = 0; }
  CopyFrom(from: unknown, count: unknown = 0) {
    if (!(from instanceof TStream)) return 0;
    if (!num(count)) from.Position = 0; // Count = 0: the whole source
    const at = from.Position, all = from.rest(), b = num(count) ? all.subarray(0, num(count)) : all;
    from.Position = at + b.length;
    this.put(b.slice());
    return b.length;
  }
  WriteBuffer() { /* */ }
  ReadBuffer() { /* */ }
}
registerBuiltin('TStream', TStream);
registerBuiltin('TMemoryStream', class TMemoryStream extends TStream {});
registerBuiltin('TFileStream', class TFileStream extends TStream {});
/** Text is kept as UTF-8, whatever encoding the code asks for: every service the forms call expects UTF-8. */
export class TStringStream extends TStream {
  override Create(s?: unknown) { this.data = new TextEncoder().encode(str(s ?? '')); }
  get DataString() { return new TextDecoder().decode(this.data); }
  WriteString(s: unknown) { this.put(new TextEncoder().encode(str(s))); }
}
registerBuiltin('TStringStream', TStringStream);
registerBuiltin('TBlobStream', class TBlobStream extends TStream {});

/** TIniFile / TRegIniFile / TRegistry backed by localStorage; a file installed next to SmartBank.exe
 *  (web/bin, see binfiles.ts) is read from there, with what the program writes kept on top of it.
 *  Names are case-insensitive, as in Windows INI files. */
type IniDict = Record<string, Record<string, string | null> | null>;
export class TIniFile extends TObject {
  private key = 'ini:';
  private name = '';
  Create(name?: unknown) { this.name = str(name ?? 'default'); this.key = 'ini:' + this.name.toLowerCase(); }
  FileName() { return this.name; }
  private local(): IniDict {
    try { return JSON.parse(localStorage.getItem(this.key) ?? '{}'); } catch { return {}; }
  }
  private saveLocal(d: IniDict) {
    try { localStorage.setItem(this.key, JSON.stringify(d)); } catch { /* */ }
  }
  /** The effective contents: the installed file (if any) with the local changes applied. */
  private load(): Record<string, Record<string, string>> {
    const base = binIni(this.name);
    const loc = this.local();
    if (!base) {
      const d: Record<string, Record<string, string>> = {};
      for (const [s, kv] of Object.entries(loc)) if (kv) d[s] = Object.fromEntries(Object.entries(kv).filter(([, v]) => v != null)) as Record<string, string>;
      return d;
    }
    const d: Record<string, Record<string, string>> = {};
    for (const [s, kv] of base) d[s] = Object.fromEntries(kv);
    for (const [s, kv] of Object.entries(loc)) {
      const bs = Object.keys(d).find((k) => k.toLowerCase() === s.toLowerCase()) ?? s;
      if (kv === null) { delete d[bs]; continue; }
      const sec = (d[bs] ??= {});
      for (const [k, v] of Object.entries(kv)) {
        const bk = Object.keys(sec).find((x) => x.toLowerCase() === k.toLowerCase()) ?? k;
        if (v === null) delete sec[bk]; else sec[bk] = v;
      }
    }
    return d;
  }
  private sec(sec: unknown) {
    const d = this.load(); const l = str(sec).toLowerCase();
    const k = Object.keys(d).find((x) => x.toLowerCase() === l);
    return k === undefined ? undefined : d[k];
  }
  private val(sec: unknown, k: unknown): string | undefined {
    const s = this.sec(sec); if (!s) return undefined;
    const l = str(k).toLowerCase();
    const kk = Object.keys(s).find((x) => x.toLowerCase() === l);
    return kk === undefined ? undefined : s[kk];
  }
  private edit(f: (d: IniDict) => void) { const d = this.local(); f(d); this.saveLocal(d); }
  ReadString(sec: unknown, k: unknown, d: unknown) { return this.val(sec, k) ?? str(d); }
  WriteString(sec: unknown, k: unknown, v: unknown) {
    this.edit((d) => { const s = str(sec); const cur = d[s]; d[s] = { ...(cur ?? {}), [str(k)]: str(v) }; });
  }
  ReadInteger(sec: unknown, k: unknown, d: unknown) {
    const v = this.val(sec, k); if (v === undefined || v.trim() === '') return num(d);
    const t = v.trim(); const n = /^\$[0-9a-f]+$/i.test(t) ? parseInt(t.slice(1), 16) : /^-?\d+$/.test(t) ? parseInt(t, 10) : NaN;
    return Number.isNaN(n) ? num(d) : n;
  }
  WriteInteger(sec: unknown, k: unknown, v: unknown) { this.WriteString(sec, k, String(num(v))); }
  ReadBool(sec: unknown, k: unknown, d: unknown) { const v = this.val(sec, k); return v === undefined ? !!d : this.ReadInteger(sec, k, d ? 1 : 0) !== 0; }
  WriteBool(sec: unknown, k: unknown, v: unknown) { this.WriteString(sec, k, v ? '1' : '0'); }
  ReadFloat(sec: unknown, k: unknown, d: unknown) { const v = this.val(sec, k); return v === undefined ? num(d) : num(v); }
  WriteFloat(sec: unknown, k: unknown, v: unknown) { this.WriteString(sec, k, String(num(v))); }
  ReadDate(sec: unknown, k: unknown, d: unknown) { return this.ReadFloat(sec, k, d); }
  WriteDate(sec: unknown, k: unknown, v: unknown) { this.WriteFloat(sec, k, v); }
  SectionExists(sec: unknown) { return this.sec(sec) !== undefined; }
  ValueExists(sec: unknown, k: unknown) { return this.val(sec, k) !== undefined; }
  EraseSection(sec: unknown) { this.edit((d) => { if (binIni(this.name)) d[str(sec)] = null; else delete d[str(sec)]; }); }
  DeleteKey(sec: unknown, k: unknown) {
    this.edit((d) => { const s = str(sec); if (binIni(this.name)) d[s] = { ...(d[s] ?? {}), [str(k)]: null }; else if (d[s]) delete d[s]![str(k)]; });
  }
  ReadSection(sec: unknown, sl: unknown) { if (sl instanceof TStrings) for (const k of Object.keys(this.sec(sec) ?? {})) sl.Add(k); }
  ReadSections(sl: unknown) { if (sl instanceof TStrings) for (const k of Object.keys(this.load())) sl.Add(k); }
  ReadSectionValues(sec: unknown, sl: unknown) {
    if (sl instanceof TStrings) for (const [k, v] of Object.entries(this.sec(sec) ?? {})) sl.Add(k + '=' + v);
  }
  UpdateFile() { /* */ }
}
registerBuiltin('TIniFile', TIniFile);
registerBuiltin('TMemIniFile', TIniFile);
registerBuiltin('TRegIniFile', TIniFile);

export const HKEY = { HKEY_CLASSES_ROOT: 0x80000000, HKEY_CURRENT_USER: 0x80000001, HKEY_LOCAL_MACHINE: 0x80000002, HKEY_USERS: 0x80000003 };
/** Windows registry: the browser has none, so only what the program itself wrote is found (localStorage). */
class TRegistry extends TIniFile {
  RootKey: unknown = HKEY.HKEY_CURRENT_USER;
  LazyWrite = true;
  Access: unknown = 0;
  CurrentPath = '';
  override Create() { super.Create('registry'); }
  private path(p: unknown) { const s = str(p).replace(/^\\+|\\+$/g, ''); return `${num(this.RootKey)}\\${s}`; }
  KeyExists(p: unknown) { return super.SectionExists(this.path(p)); }
  OpenKey(p: unknown, canCreate: unknown = false) {
    if (!canCreate && !this.KeyExists(p)) return false;
    this.CurrentPath = this.path(p);
    return true;
  }
  OpenKeyReadOnly(p: unknown) { return this.OpenKey(p, false); }
  CreateKey(p: unknown) { super.WriteString(this.path(p), '', ''); return true; }
  CloseKey() { this.CurrentPath = ''; }
  override ValueExists(name: unknown) { return super.ValueExists(this.CurrentPath, name); }
  private need(name: unknown) {
    if (!this.ValueExists(name)) throw new PasException('ERegistryException', `Failed to get data for '${str(name)}'`, ['exception']);
  }
  override ReadString(name: unknown) { return super.ReadString(this.CurrentPath, name, ''); }
  override WriteString(name: unknown, v: unknown) { super.WriteString(this.CurrentPath, name, v); }
  override ReadInteger(name: unknown) { this.need(name); return super.ReadInteger(this.CurrentPath, name, 0); }
  override WriteInteger(name: unknown, v: unknown) { this.WriteString(name, String(num(v))); }
  override ReadBool(name: unknown) { return this.ReadInteger(name) !== 0; }
  override WriteBool(name: unknown, v: unknown) { this.WriteString(name, v ? '1' : '0'); }
  DeleteValue(name: unknown) { const had = this.ValueExists(name); super.DeleteKey(this.CurrentPath, name); return had; }
}
registerBuiltin('TRegistry', TRegistry);

export { routine };
