/* Indy TIdHTTP (requests go through the API: POST /api/http, hosts of SB_HTTP_HOSTS) and TXMLDocument. */
import { PasException, TObject } from '../core';
import { registerBuiltin } from '../env';
import { defineGlobal } from '../stdlib';
import { num, str } from '../pascal';
import { logger } from '../log';
import { api } from '../../api';
import { base64ToBlob, blobToBase64, readFile } from '../files';
import { TComponent } from './component';
import { Indexed, TStream, TStrings, decodeText } from './classes';

/** TIdHeaderList: `Name: value` lines. */
class TIdHeaderList extends TStrings {
  AddValue(name: unknown, value: unknown) { this.Add(`${str(name)}: ${str(value)}`); }
  pairs(): [string, string][] {
    return this.list().flatMap((l) => { const i = l.indexOf(':'); return i > 0 ? [[l.slice(0, i).trim(), l.slice(i + 1).trim()] as [string, string]] : []; });
  }
}
class TIdHttpMessage extends TObject {
  CustomHeaders = new TIdHeaderList();
  RawHeaders = new TIdHeaderList();
  ContentType = ''; Accept = ''; AcceptCharSet = ''; UserAgent = ''; BasicAuthentication = false;
  Username = ''; Password = ''; ContentLength = 0; CharSet = ''; ResponseCode = 0; ResponseText = '';
  CacheControl = ''; Pragma = ''; Connection = ''; Location = ''; ContentStream: unknown = null;
}

const b64 = (b: Uint8Array) => blobToBase64(new Blob([b as BlobPart]));
const utf8 = (s: string) => new TextEncoder().encode(s);

export class TIdHTTP extends TComponent {
  Request = new TIdHttpMessage();
  Response = new TIdHttpMessage();
  ResponseCode = 0;
  ResponseText = '';
  IOHandler: unknown = null;
  HandleRedirects = false;
  ConnectTimeout = 0;
  ReadTimeout = 0;
  ProxyParams = new TIdHttpMessage();

  private headers(type: string): [string, string][] {
    const q = this.Request;
    const h = new Map<string, [string, string]>();
    const set = (k: string, v: string) => { if (v) h.set(k.toLowerCase(), [k, v]); };
    let ct = str(q.ContentType) || type;
    if (ct && str(q.CharSet) && !/charset=/i.test(ct)) ct += `; charset=${str(q.CharSet)}`;
    set('Content-Type', ct);
    set('Accept', str(q.Accept) || 'text/html, */*');
    set('Accept-Charset', str(q.AcceptCharSet));
    set('User-Agent', str(q.UserAgent) || 'Mozilla/3.0 (compatible; Indy Library)');
    set('Cache-Control', str(q.CacheControl));
    set('Pragma', str(q.Pragma));
    if (q.BasicAuthentication) {
      let bin = '';
      for (const c of utf8(`${str(q.Username)}:${str(q.Password)}`)) bin += String.fromCharCode(c);
      set('Authorization', `Basic ${btoa(bin)}`);
    }
    for (const [k, v] of q.CustomHeaders.pairs()) set(k, v);
    return [...h.values()];
  }

  private async send(method: 'GET' | 'POST' | 'PUT' | 'DELETE' | 'HEAD', url: unknown, source?: unknown, target?: unknown) {
    const to = str(url);
    let body = '', type = '';
    if (source instanceof TStream) { source.Position = 0; body = await b64(source.rest()); }
    else if (source instanceof TStrings) {
      // form fields, one `name=value` per line
      body = await b64(utf8(source.list().map((l) => { const i = l.indexOf('='); return i < 0 ? encodeURIComponent(l) : `${l.slice(0, i)}=${encodeURIComponent(l.slice(i + 1))}`; }).join('&')));
      type = 'application/x-www-form-urlencoded';
    } else if (typeof source === 'string') { // Post(URL, FileName)
      const f = readFile(source);
      if (!f) throw new PasException('EFOpenError', `Cannot open file "${source}". The system cannot find the file specified`, ['estreamerror', 'exception']);
      body = await blobToBase64(f);
    }
    const refused = (why: string) => {
      logger.warn(`TIdHTTP.${method} ${to.split('?')[0]} — ${why}`);
      return new PasException('EIdSocketError', `Socket Error # 10061\nConnection refused (${to.split('?')[0]}).\n${why}`, ['eidexception', 'exception']);
    };
    if (!api.http) throw refused('HTTP requests need the real API');
    let r;
    try {
      r = await api.http({ source: str(this.Name), method, url: to, headers: this.headers(type), body, redirects: !!this.HandleRedirects,
        timeoutMs: Math.max(0, num(this.ReadTimeout)) });
    } catch (e) { throw refused((e as Error).message); }
    const bytes = new Uint8Array(await base64ToBlob(r.body).arrayBuffer());
    const p = this.Response;
    p.RawHeaders.Clear();
    for (const [k, v] of r.headers) p.RawHeaders.AddValue(k, v);
    const head = (n: string) => r.headers.find(([k]) => k.toLowerCase() === n)?.[1] ?? '';
    p.ContentType = head('content-type').split(';')[0];
    p.CharSet = /charset="?([^";\s]+)/i.exec(head('content-type'))?.[1] ?? '';
    p.Location = head('location');
    p.ContentLength = bytes.length;
    this.ResponseCode = p.ResponseCode = r.status;
    this.ResponseText = p.ResponseText = `HTTP/1.1 ${r.status} ${r.reason}`;
    const text = () => {
      if (p.CharSet) try { return new TextDecoder(p.CharSet).decode(bytes); } catch { /* unknown name */ }
      return decodeText(bytes);
    };
    if (r.status >= 300) {
      const e = new PasException('EIdHTTPProtocolException', this.ResponseText, ['eidreplyrfcerror', 'eidexception', 'exception']);
      Object.assign(e, { errorCode: r.status, errorMessage: text() });
      throw e;
    }
    if (target instanceof TStream) { target.put(bytes); return undefined; }
    return text();
  }
  Get(url: unknown, target?: unknown) { return this.send('GET', url, undefined, target); }
  Post(url: unknown, source?: unknown, target?: unknown) { return this.send('POST', url, source, target); }
  Put(url: unknown, source?: unknown, target?: unknown) { return this.send('PUT', url, source, target); }
  Delete(url: unknown) { return this.send('DELETE', url); }
  Head(url: unknown) { return this.send('HEAD', url); }
  Disconnect() { /* */ }
  get Connected() { return false; }
}
registerBuiltin('TIdHTTP', TIdHTTP);

const pathEncode = (s: string) => encodeURI(s).replace(/%25([0-9A-F]{2})/gi, '%$1');
defineGlobal('TIdURI', new class TIdURI extends TObject {
  ParamsEncode(s: unknown) { return encodeURIComponent(str(s)); }
  PathEncode(s: unknown) { return pathEncode(str(s)); }
  URLEncode(s: unknown) { return pathEncode(str(s)); }
  URLDecode(s: unknown) { try { return decodeURIComponent(str(s)); } catch { return str(s); } }
}());

/* ------------------------------------------------------------------ TXMLDocument (IXMLNode, IXMLNodeList) */

class TXMLNodeList extends TObject {
  constructor(private nodes: TXMLNode[]) { super(); }
  get Count() { return this.nodes.length; }
  Get(i: unknown) {
    const n = this.nodes[num(i)];
    if (!n) throw new PasException('EXMLDocError', `Node index out of range (${num(i)})`, ['exception']);
    return n;
  }
  FindNode(name: unknown) { const l = str(name); return this.nodes.find((n) => n.NodeName === l || n.LocalName === l) ?? null; }
  /** ChildNodes[i], or ChildNodes['Name']: a missing node reads as an empty one (doNodeAutoCreate). */
  pindex(idx: unknown[]) {
    if (typeof idx[0] !== 'string') return this.Get(idx[0]);
    return this.FindNode(idx[0]) ?? new TXMLNode(new Document().createElement(/^[A-Za-z_][\w.-]*$/.test(idx[0]) ? idx[0] : 'node'));
  }
  /** The document's root element (not its comments or processing instructions). */
  element() { return this.nodes.find((n) => n.isElement()) ?? null; }
  First() { return this.nodes[0] ?? null; }
  Last() { return this.nodes[this.nodes.length - 1] ?? null; }
  IndexOf(n: unknown) { return typeof n === 'string' ? this.nodes.findIndex((x) => x.NodeName === n) : this.nodes.indexOf(n as TXMLNode); }
}
class TXMLNode extends TObject {
  private children: TXMLNodeList | null = null;
  constructor(private dom: Node, private parent: TXMLNode | null = null) { super(); }
  isElement() { return this.dom.nodeType === Node.ELEMENT_NODE; }
  get NodeName() { return this.dom.nodeName; }
  get LocalName() { return (this.dom as Element).localName ?? this.dom.nodeName; }
  get Text() { return this.dom.textContent ?? ''; }
  get NodeValue() { return this.dom.textContent || null; }
  get XML() { return new XMLSerializer().serializeToString(this.dom); }
  get IsTextElement() { return this.dom.childNodes.length === 1 && this.dom.firstChild!.nodeType === Node.TEXT_NODE; }
  get ParentNode() { return this.parent; }
  get HasChildNodes() { return this.ChildNodes.Count > 0; }
  get ChildNodes() {
    // white space between elements is not a node (poPreserveWhiteSpace is off)
    return this.children ??= new TXMLNodeList([...this.dom.childNodes]
      .filter((n) => n.nodeType !== Node.TEXT_NODE || n.textContent!.trim()).map((n) => new TXMLNode(n, this)));
  }
  get Attributes() { return new Indexed((i) => (this.dom as Element).getAttribute?.(str(i[0])) ?? null); }
  HasAttribute(name: unknown) { return (this.dom as Element).hasAttribute?.(str(name)) ?? false; }
  GetAttribute(name: unknown) { return (this.dom as Element).getAttribute?.(str(name)) ?? null; }
  private sibling(d: number) { const l = this.parent?.ChildNodes; const i = l ? l.IndexOf(this) + d : -1; return l && i >= 0 && i < l.Count ? l.Get(i) : null; }
  NextSibling() { return this.sibling(1); }
  PreviousSibling() { return this.sibling(-1); }
}

export class TXMLDocument extends TComponent {
  FileName = '';
  XML = new TStrings();
  private dom_: TXMLNode | null = null;
  private parsed = '';
  private parse(xml: string) {
    this.dom_ = null;
    const d = new DOMParser().parseFromString(xml.replace(/^\uFEFF/, '').trimStart(), 'application/xml');
    const err = d.getElementsByTagName('parsererror')[0];
    if (err) throw new PasException('EDOMParseError', (err.textContent ?? 'Invalid XML').trim().split('\n').slice(0, 2).join('\n'), ['edomexception', 'exception']);
    this.parsed = xml;
    this.dom_ = new TXMLNode(d);
  }
  private parseBytes(b: Uint8Array) {
    const declared = /^\s*<\?xml[^>]*encoding=["']([\w-]+)["']/i.exec(new TextDecoder('latin1').decode(b.subarray(0, 200)))?.[1];
    let text: string | null = null;
    if (declared && !/^utf-?(8|16)$/i.test(declared)) try { text = new TextDecoder(declared).decode(b); } catch { /* unknown name */ }
    text ??= decodeText(b);
    this.XML.Text = text;
    this.parse(text);
  }
  /** The whole stream, wherever its Position is: AboutBanks passes the stream Get has just written. */
  LoadFromStream(from: unknown) { if (from instanceof TStream) this.parseBytes(from.bytes()); }
  LoadFromXML(xml: unknown) { this.XML.Text = str(xml); this.parse(str(xml)); }
  async LoadFromFile(name?: unknown) {
    const n = str(name ?? '') || str(this.FileName);
    const f = readFile(n);
    if (!f) throw new PasException('EFOpenError', `Cannot open file "${n}". The system cannot find the file specified`, ['estreamerror', 'exception']);
    this.FileName = n;
    this.parseBytes(new Uint8Array(await f.arrayBuffer()));
  }
  get Active() { return !!this.dom_; }
  set Active(v: unknown) { void this.setActive(!!v); }
  private setActive(v: boolean) {
    if (!v) { this.dom_ = null; return; }
    if (this.dom_ && this.parsed) return;
    if (str(this.XML.Text).trim()) this.parse(this.XML.Text);
  }
  get DocumentElement() { this.setActive(true); return this.dom_?.ChildNodes.element() ?? null; }
  get ChildNodes() { this.setActive(true); return this.dom_?.ChildNodes ?? new TXMLNodeList([]); }
  get Node() { return this.dom_; }
  SaveToStream(to: unknown) { if (to instanceof TStream) to.put(utf8(this.dom_?.XML ?? '')); }
}
registerBuiltin('TXMLDocument', TXMLDocument);
