import React, { useEffect, useRef, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import * as pdfjsLib from 'pdfjs-dist';
import ePub, { Book, Rendition } from 'epubjs';
import {
  ArrowLeft,
  Bookmark,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Download,
  FileText,
  GitCompare,
  List,
  Loader2,
  Pause,
  Play,
  Settings2,
  Square,
  Trash2,
  Volume2,
  ZoomIn,
  ZoomOut,
  AlertTriangle,
  CheckCircle2,
  X,
} from 'lucide-react';
import api from '../api/client';

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url,
).toString();

interface DiffItem {
  text: string;
  page?: number;
  href?: string;
}

interface CompareResult {
  folder_name: string;
  similarity_percent: number;
  pdf_page_count: number;
  epub_chapter_count: number;
  pdf_word_count: number;
  epub_word_count: number;
  missing_in_epub: (DiffItem | string)[];
  extra_in_epub: (DiffItem | string)[];
}

export const PostProdEpubCompareViewer: React.FC = () => {
  const { projectId } = useParams<{ projectId?: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const customPdfUrl = searchParams.get('pdfUrl');
  const customEpubUrl = searchParams.get('epubUrl');
  const customCoverUrl = searchParams.get('coverUrl');
  const customTitle = searchParams.get('title');
  const customBackUrl = searchParams.get('backUrl');

  const [folderName, setFolderName] = useState<string | null>(
    projectId && !/^\d+$/.test(projectId) ? projectId : null
  );
  const [projectName, setProjectName] = useState<string | null>(customTitle);

  // Resolve numeric projectId -> folder_name & project_name
  useEffect(() => {
    if (customPdfUrl || customEpubUrl) return;
    if (!projectId) return;
    if (!/^\d+$/.test(projectId)) {
      setFolderName(projectId);
      setProjectName(projectId);
      return;
    }
    let cancelled = false;
    api
      .get(`/post-prod/epub-validator/projects/${projectId}`)
      .then((res) => {
        if (!cancelled) {
          if (res.data?.folder_name) setFolderName(res.data.folder_name);
          setProjectName(res.data?.project_name || res.data?.folder_name || projectId);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setFolderName(projectId);
          setProjectName(projectId);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [folderName]);

  // PDF.js state
  const pdfScrollRef = useRef<HTMLDivElement | null>(null);
  const pdfCanvasRefs = useRef<Record<number, HTMLCanvasElement | null>>({});
  const pdfDocRef = useRef<pdfjsLib.PDFDocumentProxy | null>(null);
  const [pdfPage, setPdfPage] = useState(1);
  const [pdfNumPages, setPdfNumPages] = useState(0);
  const [pdfScale, setPdfScale] = useState(1.2);
  const [pdfLoading, setPdfLoading] = useState(true);
  const [pdfError, setPdfError] = useState<string | null>(null);
  const [coverUrl, setCoverUrl] = useState<string | null>(null);
  const [pdfOutline, setPdfOutline] = useState<any[]>([]);
  const [showPdfOutline, setShowPdfOutline] = useState(false);

  // EPUB.js state
  const epubContainerRef = useRef<HTMLDivElement | null>(null);
  const epubBookRef = useRef<Book | null>(null);
  const epubRenditionRef = useRef<Rendition | null>(null);
  const [epubLoading, setEpubLoading] = useState(true);
  const [epubError, setEpubError] = useState<string | null>(null);
  const [epubLocationLabel, setEpubLocationLabel] = useState<string>('');
  const [epubCurrentCfi, setEpubCurrentCfi] = useState<string>('');
  const [tocItems, setTocItems] = useState<any[]>([]);
  const [showTocSidebar, setShowTocSidebar] = useState(false);
  const [showSettingsPanel, setShowSettingsPanel] = useState(false);
  const [epubTheme, setEpubTheme] = useState<'light' | 'sepia' | 'dark'>('light');
  const [epubFontSize, setEpubFontSize] = useState(100);
  const [epubLineHeight, setEpubLineHeight] = useState(1.5);
  const [bookmarks, setBookmarks] = useState<{ cfi: string; label: string; createdAt: string }[]>([]);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [isPaused, setIsPaused] = useState(false);

  // FastAPI Comparison state
  const [compareData, setCompareData] = useState<CompareResult | null>(null);
  const [compareLoading, setCompareLoading] = useState(false);
  const [compareError, setCompareError] = useState<string | null>(null);
  const [showDiffPanel, setShowDiffPanel] = useState(false);
  const [diffSearch, setDiffSearch] = useState('');

  const backUrl = (() => {
    if (customBackUrl) return customBackUrl;
    const qs = searchParams.toString();
    return `/post-production/epub-validator/${projectId}${qs ? `?${qs}` : ''}`;
  })();

  // Load PDF via PDF.js
  useEffect(() => {
    const targetPdfUrl = customPdfUrl || (folderName ? `/post-prod/epub-validator/pdf/${encodeURIComponent(folderName)}` : null);
    if (!targetPdfUrl) return;
    let cancelled = false;
    setPdfLoading(true);
    setPdfError(null);

    const loadPdf = async () => {
      try {
        const res = await api.get(targetPdfUrl, {
          responseType: 'arraybuffer',
        });
        if (cancelled) return;
        const loadingTask = pdfjsLib.getDocument({ data: new Uint8Array(res.data) });
        const doc = await loadingTask.promise;
        if (cancelled) return;
        pdfDocRef.current = doc;
        setPdfNumPages(doc.numPages);
        setPdfPage(1);
        doc.getOutline().then((outline) => {
          if (!cancelled) setPdfOutline(outline || []);
        }).catch(() => {});
      } catch (err: any) {
        if (!cancelled) {
          setPdfError(err?.response?.data?.detail || err?.message || 'Failed to load PDF');
        }
      } finally {
        if (!cancelled) setPdfLoading(false);
      }
    };

    loadPdf();
    return () => {
      cancelled = true;
      try {
        if (typeof (pdfDocRef.current as any)?.destroy === 'function') {
          (pdfDocRef.current as any).destroy().catch(() => {});
        }
      } catch {}
      pdfDocRef.current = null;
    };
  }, [folderName, customPdfUrl]);

  // Load Cover image if available
  useEffect(() => {
    const targetCoverUrl = customCoverUrl || (folderName ? `/post-prod/epub-validator/cover/${encodeURIComponent(folderName)}` : null);
    if (!targetCoverUrl) return;
    let cancelled = false;
    let objectUrl: string | null = null;

    api
      .get(targetCoverUrl, {
        responseType: 'blob',
      })
      .then((res) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(res.data);
        setCoverUrl(objectUrl);
      })
      .catch(() => {
        if (!cancelled) setCoverUrl(null);
      });

    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [folderName, customCoverUrl]);

  // Render all PDF pages vertically for continuous scrolling
  useEffect(() => {
    const doc = pdfDocRef.current;
    if (!doc || pdfNumPages === 0) return;
    let cancelled = false;

    const renderAllPages = async () => {
      for (let pageNum = 1; pageNum <= pdfNumPages; pageNum++) {
        if (cancelled) return;
        const canvas = pdfCanvasRefs.current[pageNum];
        if (!canvas) continue;
        try {
          const page = await doc.getPage(pageNum);
          if (cancelled) return;
          const dpr = Math.min(window.devicePixelRatio || 1, 2);
          const viewport = page.getViewport({ scale: pdfScale });
          const ctx = canvas.getContext('2d');
          if (!ctx) continue;
          canvas.width = Math.floor(viewport.width * dpr);
          canvas.height = Math.floor(viewport.height * dpr);
          canvas.style.width = `${Math.floor(viewport.width)}px`;
          canvas.style.height = `${Math.floor(viewport.height)}px`;
          await page.render({
            canvasContext: ctx,
            viewport,
            transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined,
            canvas,
          }).promise;
        } catch {
          // Ignore cancelled render
        }
      }
    };

    renderAllPages();
    return () => {
      cancelled = true;
    };
  }, [pdfScale, pdfNumPages]);

  const scrollToPdfPage = (targetPage: number) => {
    const clamped = Math.max(1, Math.min(pdfNumPages, targetPage));
    setPdfPage(clamped);
    const canvas = pdfCanvasRefs.current[clamped];
    if (canvas) {
      canvas.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  const handlePdfOutlineClick = async (item: any) => {
    const doc = pdfDocRef.current;
    if (!doc || !item?.dest) return;
    try {
      const dest = typeof item.dest === 'string' ? await doc.getDestination(item.dest) : item.dest;
      if (Array.isArray(dest) && dest[0]) {
        const pageIndex = await doc.getPageIndex(dest[0]);
        scrollToPdfPage(pageIndex + 1);
      }
    } catch {
      // Ignore invalid destination
    }
  };

  // Load EPUB via EPUB.js
  useEffect(() => {
    const targetEpubUrl = customEpubUrl || (folderName ? `/post-prod/epub-validator/epub/${encodeURIComponent(folderName)}` : null);
    if (!targetEpubUrl) return;
    let cancelled = false;
    setEpubLoading(true);
    setEpubError(null);

    const loadEpub = async () => {
      try {
        const res = await api.get(targetEpubUrl, {
          responseType: 'arraybuffer',
        });
        if (cancelled || !epubContainerRef.current) return;

        const book = ePub(res.data);
        epubBookRef.current = book;
        const rendition = book.renderTo(epubContainerRef.current, {
          width: '100%',
          height: '100%',
          flow: 'scrolled-doc',
          spread: 'none',
        });
        epubRenditionRef.current = rendition;

        rendition.on('relocated', (location: any) => {
          const cfi = location?.start?.cfi;
          if (cfi) {
            setEpubCurrentCfi(cfi);
            if ((book.locations as any)?.total > 0) {
              const loc = book.locations.locationFromCfi(cfi);
              const totalLoc = (book.locations as any).total;
              if (typeof loc === 'number') {
                setEpubLocationLabel(`${loc + 1} / ${totalLoc}`);
                return;
              }
            }
          }
          const idx = location?.start?.index;
          const total = (book as any)?.spine?.length || 0;
          if (typeof idx === 'number' && total > 0) {
            setEpubLocationLabel(`${idx + 1} / ${total}`);
          }
        });

        book.ready.then(() => book.locations.generate(1600)).then(() => {
          if (cancelled) return;
          const loc = (rendition as any).currentLocation?.();
          const cfi = loc?.start?.cfi;
          if (cfi && (book.locations as any)?.total > 0) {
            const current = book.locations.locationFromCfi(cfi);
            if (typeof current === 'number') {
              setEpubLocationLabel(`${current + 1} / ${(book.locations as any).total}`);
            }
          }
        }).catch(() => {});

        book.loaded.navigation.then((nav: any) => {
          if (!cancelled) setTocItems(nav?.toc || []);
        }).catch(() => {});

        await rendition.display();
      } catch (err: any) {
        if (!cancelled) {
          setEpubError(err?.response?.data?.detail || err?.message || 'Failed to load EPUB');
        }
      } finally {
        if (!cancelled) setEpubLoading(false);
      }
    };

    loadEpub();
    return () => {
      cancelled = true;
      try {
        if (typeof (epubRenditionRef.current as any)?.destroy === 'function') {
          (epubRenditionRef.current as any).destroy();
        }
      } catch {}
      try {
        if (typeof (epubBookRef.current as any)?.destroy === 'function') {
          (epubBookRef.current as any).destroy();
        }
      } catch {}
      epubRenditionRef.current = null;
      epubBookRef.current = null;
    };
  }, [folderName, customEpubUrl]);

  // Apply EPUB theme, font size, and line height
  useEffect(() => {
    const rendition = epubRenditionRef.current;
    if (!rendition) return;
    const themes: Record<'light' | 'sepia' | 'dark', { bg: string; fg: string }> = {
      light: { bg: '#ffffff', fg: '#111827' },
      sepia: { bg: '#f4ecd8', fg: '#5b4636' },
      dark: { bg: '#18181b', fg: '#e4e4e7' },
    };
    const t = themes[epubTheme];
    rendition.themes.default({
      body: {
        background: `${t.bg} !important`,
        color: `${t.fg} !important`,
        'line-height': `${epubLineHeight} !important`,
      },
    });
    rendition.themes.fontSize(`${epubFontSize}%`);
  }, [epubTheme, epubFontSize, epubLineHeight, epubLoading]);

  // Load bookmarks from localStorage (supports both folderName and customEpubUrl/BOD viewer)
  const bookmarkKey = folderName || customEpubUrl || searchParams.get('title') || 'default';
  useEffect(() => {
    try {
      const raw = localStorage.getItem(`epub_bookmarks_${bookmarkKey}`);
      setBookmarks(raw ? JSON.parse(raw) : []);
    } catch {
      setBookmarks([]);
    }
  }, [bookmarkKey]);

  const saveBookmarks = (next: { cfi: string; label: string; createdAt: string }[]) => {
    setBookmarks(next);
    try {
      localStorage.setItem(`epub_bookmarks_${bookmarkKey}`, JSON.stringify(next));
    } catch {
      // ignore
    }
  };

  const addBookmark = () => {
    if (!epubCurrentCfi) return;
    if (bookmarks.some((b) => b.cfi === epubCurrentCfi)) return;
    const next = [
      {
        cfi: epubCurrentCfi,
        label: epubLocationLabel || 'Bookmark',
        createdAt: new Date().toLocaleTimeString(),
      },
      ...bookmarks,
    ];
    saveBookmarks(next);
  };

  const activeReadElRef = useRef<HTMLElement | null>(null);

  const clearReadHighlight = () => {
    if (activeReadElRef.current) {
      activeReadElRef.current.style.backgroundColor = '';
      activeReadElRef.current = null;
    }
  };

  const stopReadAloud = () => {
    window.speechSynthesis?.cancel();
    clearReadHighlight();
    setIsSpeaking(false);
    setIsPaused(false);
  };

  const toggleReadAloud = () => {
    if (!window.speechSynthesis) return;
    if (isSpeaking) {
      if (isPaused) {
        window.speechSynthesis.resume();
        setIsPaused(false);
      } else {
        window.speechSynthesis.pause();
        setIsPaused(true);
      }
      return;
    }
    const rendition = epubRenditionRef.current;
    if (!rendition) return;
    const contents = (rendition as any).getContents?.() || [];
    const blocks: HTMLElement[] = [];
    contents.forEach((c: any) => {
      const doc: Document | undefined = c?.document;
      if (!doc?.body) return;
      const els = doc.body.querySelectorAll('p, h1, h2, h3, h4, h5, h6, li, blockquote');
      els.forEach((el) => {
        if ((el as HTMLElement).innerText?.trim()) {
          blocks.push(el as HTMLElement);
        }
      });
    });
    if (blocks.length === 0) return;

    window.speechSynthesis.cancel();
    clearReadHighlight();
    setIsSpeaking(true);
    setIsPaused(false);

    let idx = 0;
    const speakNext = () => {
      if (idx >= blocks.length) {
        clearReadHighlight();
        setIsSpeaking(false);
        setIsPaused(false);
        return;
      }
      const el = blocks[idx++];
      const text = el.innerText?.trim();
      if (!text) {
        speakNext();
        return;
      }
      clearReadHighlight();
      activeReadElRef.current = el;
      el.style.backgroundColor = 'rgba(99, 102, 241, 0.14)';
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });

      const utterance = new SpeechSynthesisUtterance(text);
      utterance.onend = () => speakNext();
      utterance.onerror = () => {
        clearReadHighlight();
        setIsSpeaking(false);
        setIsPaused(false);
      };
      window.speechSynthesis.speak(utterance);
    };

    speakNext();
  };

  useEffect(() => {
    return () => {
      window.speechSynthesis?.cancel();
    };
  }, []);

  // Load FastAPI comparison (commented out for now)
  /*
  useEffect(() => {
    if (!folderName) return;
    let cancelled = false;
    setCompareLoading(true);
    setCompareError(null);
    api
      .get<CompareResult>(`/post-prod/epub-validator/compare/${encodeURIComponent(folderName)}`)
      .then((res) => {
        if (!cancelled) setCompareData(res.data);
      })
      .catch((err: any) => {
        if (!cancelled) {
          setCompareData(null);
          setCompareError(err?.response?.data?.detail || err?.message || 'Comparison failed');
        }
      })
      .finally(() => {
        if (!cancelled) setCompareLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [folderName]);
  */

  return (
    <div className="flex flex-col h-screen bg-background text-text overflow-hidden">
      {/* Top Bar */}
      <header className="flex items-center justify-between px-4 py-2.5 bg-surface border-b border-border shrink-0 gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={() => navigate(backUrl)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-border bg-background hover:bg-muted/20 text-xs font-semibold text-text transition-colors cursor-pointer"
          >
            <ArrowLeft size={14} />
            Back
          </button>
          <div className="min-w-0">
            <h1 className="text-sm font-bold text-text m-0 truncate">
              PDF vs EPUB Viewer — {projectName || folderName || projectId}
            </h1>
            <p className="text-[11px] text-muted m-0">
              Side-by-side browser comparison
            </p>
          </div>
        </div>

        {/* Comparison Summary Pill */}
        <div className="flex items-center gap-2 shrink-0">
          {compareLoading ? (
            <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-muted/10 border border-border text-xs text-muted">
              <Loader2 size={13} className="animate-spin" />
              Comparing...
            </span>
          ) : compareData ? (
            <>
              <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-emerald-50 border border-emerald-200 text-xs font-semibold text-emerald-800">
                <CheckCircle2 size={14} className="text-emerald-600" />
                <span>Match: {compareData.similarity_percent}%</span>
                <span className="text-emerald-700/70 font-normal">
                  ({compareData.pdf_word_count.toLocaleString()} PDF words / {compareData.epub_word_count.toLocaleString()} EPUB words)
                </span>
              </div>
              <button
                type="button"
                onClick={() => setShowDiffPanel((v) => !v)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border text-xs font-semibold transition-colors cursor-pointer ${showDiffPanel
                  ? 'bg-primary text-white border-primary'
                  : 'bg-background border-border text-text hover:bg-muted/20'
                  }`}
              >
                <GitCompare size={14} />
                Text Diff ({compareData.missing_in_epub.length + compareData.extra_in_epub.length})
              </button>
            </>
          ) : compareError ? (
            <span
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700"
              title={compareError}
            >
              <AlertTriangle size={13} />
              {compareError}
            </span>
          ) : null}
        </div>
      </header>

      {/* Text Comparison Diff Modal */}
      {showDiffPanel && compareData && (
        <div
          className="fixed inset-0 z-50 bg-black/40 backdrop-blur-[1px] flex items-center justify-center p-4"
          onClick={() => setShowDiffPanel(false)}
        >
          <div
            className="bg-white border border-border rounded-2xl shadow-2xl w-full max-w-5xl max-h-[85vh] flex flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Modal Header */}
            <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-surface shrink-0 gap-3">
              <div className="flex items-center gap-3">
                <div className="p-2 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200">
                  <GitCompare size={16} />
                </div>
                <div>
                  <h2 className="text-sm font-bold text-text m-0">
                    Text Comparison Report
                  </h2>
                  <p className="text-xs text-muted m-0">
                    Match: <span className="font-semibold text-emerald-700">{compareData.similarity_percent}%</span>
                    {' · '}
                    {compareData.pdf_word_count.toLocaleString()} PDF words ({compareData.pdf_page_count} pages)
                    {' vs '}
                    {compareData.epub_word_count.toLocaleString()} EPUB words ({compareData.epub_chapter_count} sections)
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <input
                  type="text"
                  value={diffSearch}
                  onChange={(e) => setDiffSearch(e.target.value)}
                  placeholder="Search differences..."
                  className="px-3 py-1.5 text-xs rounded-lg border border-border bg-white text-text w-56 focus:outline-none focus:ring-2 focus:ring-primary/30"
                />
                <button
                  type="button"
                  onClick={() => setShowDiffPanel(false)}
                  className="p-1.5 rounded-lg hover:bg-muted/20 text-muted cursor-pointer"
                >
                  <X size={16} />
                </button>
              </div>
            </div>

            {/* Modal Body */}
            <div className="flex-1 overflow-y-auto p-5 bg-muted/5">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                {(() => {
                  const q = diffSearch.trim().toLowerCase();
                  const normMissing = compareData.missing_in_epub.map((item) =>
                    typeof item === 'string' ? { text: item } : item
                  );
                  const normExtra = compareData.extra_in_epub.map((item) =>
                    typeof item === 'string' ? { text: item } : item
                  );
                  const missing = q
                    ? normMissing.filter((s) => s.text.toLowerCase().includes(q))
                    : normMissing;
                  const extra = q
                    ? normExtra.filter((s) => s.text.toLowerCase().includes(q))
                    : normExtra;
                  return (
                    <>
                      <div className="border border-rose-200 bg-rose-50/30 rounded-xl p-4">
                        <div className="flex items-center justify-between mb-3">
                          <div className="flex items-center gap-1.5 text-xs font-bold text-rose-800">
                            <AlertTriangle size={14} />
                            Missing in EPUB ({missing.length})
                          </div>
                          <span className="text-[11px] text-rose-600">Click to jump to PDF page</span>
                        </div>
                        {missing.length === 0 ? (
                          <p className="text-xs text-muted m-0 py-4 text-center">No matching differences.</p>
                        ) : (
                          <div className="space-y-2.5">
                            {missing.map((item, i) => (
                              <button
                                key={i}
                                type="button"
                                onClick={() => {
                                  if (item.page) {
                                    setShowDiffPanel(false);
                                    scrollToPdfPage(item.page);
                                  }
                                }}
                                className="w-full text-left bg-white border border-rose-100 hover:border-rose-300 rounded-lg p-3 text-xs text-rose-950 leading-relaxed shadow-2xs transition-colors cursor-pointer"
                              >
                                <div className="flex items-center justify-between mb-1">
                                  <span className="inline-block font-bold text-rose-600 bg-rose-50 px-1.5 py-0.5 rounded text-[10px]">
                                    #{i + 1}
                                  </span>
                                  {item.page && (
                                    <span className="text-[10px] font-semibold text-rose-700 bg-rose-50 px-2 py-0.5 rounded">
                                      PDF Page {item.page} →
                                    </span>
                                  )}
                                </div>
                                {item.text}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                      <div className="border border-amber-200 bg-amber-50/30 rounded-xl p-4">
                        <div className="flex items-center justify-between mb-3">
                          <div className="flex items-center gap-1.5 text-xs font-bold text-amber-800">
                            <AlertTriangle size={14} />
                            Extra in EPUB ({extra.length})
                          </div>
                          <span className="text-[11px] text-amber-700">Click to jump to EPUB section</span>
                        </div>
                        {extra.length === 0 ? (
                          <p className="text-xs text-muted m-0 py-4 text-center">No matching differences.</p>
                        ) : (
                          <div className="space-y-2.5">
                            {extra.map((item, i) => (
                              <button
                                key={i}
                                type="button"
                                onClick={() => {
                                  if (item.href) {
                                    setShowDiffPanel(false);
                                    const cleanHref = item.href.replace(/^OEBPS\//, '');
                                    epubRenditionRef.current?.display(cleanHref).catch(() => {
                                      epubRenditionRef.current?.display(item.href!);
                                    });
                                  }
                                }}
                                className="w-full text-left bg-white border border-amber-100 hover:border-amber-300 rounded-lg p-3 text-xs text-amber-950 leading-relaxed shadow-2xs transition-colors cursor-pointer"
                              >
                                <div className="flex items-center justify-between mb-1">
                                  <span className="inline-block font-bold text-amber-700 bg-amber-50 px-1.5 py-0.5 rounded text-[10px]">
                                    #{i + 1}
                                  </span>
                                  {item.href && (
                                    <span className="text-[10px] font-semibold text-amber-800 bg-amber-50 px-2 py-0.5 rounded truncate max-w-[180px]">
                                      {item.href.split('/').pop()} →
                                    </span>
                                  )}
                                </div>
                                {item.text}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    </>
                  );
                })()}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Split Viewers */}
      <div className="flex-1 grid grid-cols-1 lg:grid-cols-2 min-h-0 divide-y lg:divide-y-0 lg:divide-x divide-border">
        {/* Left: PDF.js Viewer */}
        <section className="flex flex-col min-h-0 bg-muted/10">
          <div className="flex items-center justify-between px-3 py-2 bg-surface border-b border-border shrink-0">
            <div className="flex items-center gap-2 text-xs font-bold text-text">
              <FileText size={14} className="text-rose-600" />
              <span>PDF</span>
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setShowPdfOutline((v) => !v)}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded border text-[11px] font-medium cursor-pointer ${
                  showPdfOutline
                    ? 'bg-rose-600 text-white border-rose-600'
                    : 'bg-background border-border text-text hover:bg-muted/20'
                }`}
                title="PDF Bookmarks"
              >
                <List size={13} />
                Bookmarks
              </button>
              <div className="w-px h-4 bg-border mx-0.5" />
              <button
                type="button"
                disabled={pdfPage <= 1}
                onClick={() => scrollToPdfPage(pdfPage - 1)}
                className="p-1 rounded border border-border bg-background disabled:opacity-40 cursor-pointer"
                title="Previous page"
              >
                <ChevronLeft size={14} />
              </button>
              <span className="text-xs font-medium px-2">
                {pdfNumPages > 0 ? `${pdfPage} / ${pdfNumPages}` : '-'}
              </span>
              <button
                type="button"
                disabled={pdfPage >= pdfNumPages}
                onClick={() => scrollToPdfPage(pdfPage + 1)}
                className="p-1 rounded border border-border bg-background disabled:opacity-40 cursor-pointer"
                title="Next page"
              >
                <ChevronRight size={14} />
              </button>
              <div className="w-px h-4 bg-border mx-1" />
              <button
                type="button"
                onClick={() => setPdfScale((s) => Math.max(0.6, +(s - 0.15).toFixed(2)))}
                className="p-1 rounded border border-border bg-background cursor-pointer"
                title="Zoom out"
              >
                <ZoomOut size={14} />
              </button>
              <span className="text-[11px] font-medium w-10 text-center">
                {Math.round(pdfScale * 100)}%
              </span>
              <button
                type="button"
                onClick={() => setPdfScale((s) => Math.min(2.4, +(s + 0.15).toFixed(2)))}
                className="p-1 rounded border border-border bg-background cursor-pointer"
                title="Zoom in"
              >
                <ZoomIn size={14} />
              </button>
            </div>
          </div>

          <div className="flex-1 flex min-h-0">
            {showPdfOutline && (
              <aside className="w-56 border-r border-border bg-surface overflow-y-auto p-3 shrink-0">
                <div className="text-[11px] font-bold uppercase tracking-wider text-muted mb-2">
                  PDF Bookmarks
                </div>
                {pdfOutline.length === 0 ? (
                  <p className="text-xs text-muted m-0">No bookmarks in PDF.</p>
                ) : (
                  <ul className="space-y-1 m-0 p-0 list-none">
                    {pdfOutline.map((item: any, idx: number) => (
                      <li key={idx}>
                        <button
                          type="button"
                          onClick={() => handlePdfOutlineClick(item)}
                          className="w-full text-left text-xs text-text hover:text-rose-600 hover:bg-muted/20 px-2 py-1 rounded truncate cursor-pointer"
                          title={item.title}
                        >
                          {item.title}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </aside>
            )}

            <div ref={pdfScrollRef} className="flex-1 overflow-auto p-4 flex flex-col items-center gap-4">
            {pdfLoading ? (
              <div className="flex items-center gap-2 text-xs text-muted mt-12">
                <Loader2 size={16} className="animate-spin" />
                Loading PDF...
              </div>
            ) : pdfError ? (
              <div className="text-xs text-rose-600 bg-rose-50 border border-rose-200 rounded-lg px-4 py-3 mt-8">
                {pdfError}
              </div>
            ) : (
              <>
                {coverUrl && (
                  <div className="flex flex-col items-center gap-1">
                    <img
                      src={coverUrl}
                      alt="Cover"
                      className="shadow-md bg-white rounded max-w-full h-auto"
                      style={{ maxHeight: `${Math.round(780 * pdfScale)}px` }}
                    />
                    <span className="text-[10px] text-muted">Cover</span>
                  </div>
                )}
                {Array.from({ length: pdfNumPages }, (_, idx) => idx + 1).map((pageNum) => (
                  <div key={pageNum} className="flex flex-col items-center gap-1">
                    <canvas
                      ref={(el) => {
                        pdfCanvasRefs.current[pageNum] = el;
                      }}
                      className="shadow-md bg-white rounded"
                    />
                    <span className="text-[10px] text-muted">Page {pageNum}</span>
                  </div>
                ))}
              </>
            )}
            </div>
          </div>
        </section>

        {/* Right: EPUB.js Viewer */}
        <section className="flex flex-col min-h-0 bg-white relative">
          <div className="flex items-center justify-between px-3 py-2 bg-surface border-b border-border shrink-0 gap-2">
            <div className="flex items-center gap-2 text-xs font-bold text-text">
              <BookOpen size={14} className="text-indigo-600" />
              <span>EPUB</span>
            </div>
            <div className="flex items-center gap-1.5">
              {searchParams.get('downloadUrl') && (
                <button
                  type="button"
                  onClick={async () => {
                    const dlUrl = searchParams.get('downloadUrl');
                    if (!dlUrl) return;
                    try {
                      const res = await api.get(dlUrl, { responseType: 'blob' });
                      const url = URL.createObjectURL(res.data);
                      const a = document.createElement('a');
                      a.href = url;
                      a.download = `${(searchParams.get('title') || 'bod-package').replace(/[^\w.-]+/g, '_')}.zip`;
                      document.body.appendChild(a);
                      a.click();
                      a.remove();
                      URL.revokeObjectURL(url);
                    } catch {
                      // ignore
                    }
                  }}
                  className="inline-flex items-center gap-1 px-2 py-1 rounded border border-border bg-background hover:bg-muted/20 text-[11px] font-medium text-text cursor-pointer"
                  title="Download BOD package"
                >
                  <Download size={13} />
                  Download
                </button>
              )}
              <button
                type="button"
                onClick={() => setShowTocSidebar((v) => !v)}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded border text-[11px] font-medium cursor-pointer ${
                  showTocSidebar
                    ? 'bg-indigo-600 text-white border-indigo-600'
                    : 'bg-background border-border text-text hover:bg-muted/20'
                }`}
                title="Table of Contents & Bookmarks"
              >
                <List size={13} />
                TOC
              </button>
              <button
                type="button"
                onClick={addBookmark}
                className="p-1 rounded border border-border bg-background hover:bg-muted/20 cursor-pointer"
                title="Bookmark current position"
              >
                <Bookmark size={13} />
              </button>
              <button
                type="button"
                onClick={toggleReadAloud}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded border text-[11px] font-medium cursor-pointer ${
                  isSpeaking
                    ? 'bg-emerald-600 text-white border-emerald-600'
                    : 'bg-background border-border text-text hover:bg-muted/20'
                }`}
                title={isSpeaking ? (isPaused ? 'Resume Read Aloud' : 'Pause Read Aloud') : 'Read Aloud'}
              >
                {isSpeaking ? (isPaused ? <Play size={12} /> : <Pause size={12} />) : <Volume2 size={13} />}
              </button>
              {isSpeaking && (
                <button
                  type="button"
                  onClick={stopReadAloud}
                  className="p-1 rounded border border-border bg-background hover:bg-rose-50 text-rose-600 cursor-pointer"
                  title="Stop Read Aloud"
                >
                  <Square size={12} />
                </button>
              )}
              <button
                type="button"
                onClick={() => setShowSettingsPanel((v) => !v)}
                className={`p-1 rounded border cursor-pointer ${
                  showSettingsPanel
                    ? 'bg-indigo-600 text-white border-indigo-600'
                    : 'bg-background border-border text-text hover:bg-muted/20'
                }`}
                title="Font, Theme & Spacing Settings"
              >
                <Settings2 size={13} />
              </button>
              <div className="w-px h-4 bg-border mx-0.5" />
              <button
                type="button"
                onClick={() => epubRenditionRef.current?.prev()}
                className="p-1 rounded border border-border bg-background cursor-pointer"
                title="Previous"
              >
                <ChevronLeft size={14} />
              </button>
              <button
                type="button"
                onClick={() => epubRenditionRef.current?.next()}
                className="p-1 rounded border border-border bg-background cursor-pointer"
                title="Next"
              >
                <ChevronRight size={14} />
              </button>
            </div>
          </div>

          {/* Reader Settings Popover */}
          {showSettingsPanel && (
            <div className="absolute right-3 top-11 z-30 w-64 bg-white border border-border rounded-xl shadow-xl p-3 space-y-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-bold text-text">Reader Settings</span>
                <button
                  type="button"
                  onClick={() => setShowSettingsPanel(false)}
                  className="p-0.5 rounded hover:bg-muted/20 text-muted cursor-pointer"
                >
                  <X size={13} />
                </button>
              </div>
              <div>
                <span className="text-[11px] font-semibold text-muted block mb-1">Theme</span>
                <div className="grid grid-cols-3 gap-1.5">
                  {(['light', 'sepia', 'dark'] as const).map((t) => (
                    <button
                      key={t}
                      type="button"
                      onClick={() => setEpubTheme(t)}
                      className={`py-1 rounded border capitalize text-[11px] font-medium cursor-pointer ${
                        epubTheme === t
                          ? 'border-indigo-600 bg-indigo-50 text-indigo-700'
                          : 'border-border bg-background text-text'
                      }`}
                    >
                      {t}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <div className="flex items-center justify-between mb-1">
                  <span className="text-[11px] font-semibold text-muted">Font Size</span>
                  <span className="text-[11px] font-medium">{epubFontSize}%</span>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setEpubFontSize((s) => Math.max(80, s - 10))}
                    className="flex-1 py-1 rounded border border-border bg-background cursor-pointer"
                  >
                    A-
                  </button>
                  <button
                    type="button"
                    onClick={() => setEpubFontSize((s) => Math.min(160, s + 10))}
                    className="flex-1 py-1 rounded border border-border bg-background cursor-pointer"
                  >
                    A+
                  </button>
                </div>
              </div>
              <div>
                <span className="text-[11px] font-semibold text-muted block mb-1">Line Spacing</span>
                <div className="grid grid-cols-3 gap-1.5">
                  {[1.2, 1.5, 1.8].map((lh) => (
                    <button
                      key={lh}
                      type="button"
                      onClick={() => setEpubLineHeight(lh)}
                      className={`py-1 rounded border text-[11px] font-medium cursor-pointer ${
                        epubLineHeight === lh
                          ? 'border-indigo-600 bg-indigo-50 text-indigo-700'
                          : 'border-border bg-background text-text'
                      }`}
                    >
                      {lh}x
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}

          <div className="flex-1 flex relative min-h-0">
            {/* TOC & Bookmarks Sidebar */}
            {showTocSidebar && (
              <aside className="w-60 border-r border-border bg-surface overflow-y-auto p-3 space-y-4 shrink-0">
                <div>
                  <div className="text-[11px] font-bold uppercase tracking-wider text-muted mb-2">
                    Table of Contents
                  </div>
                  {tocItems.length === 0 ? (
                    <p className="text-xs text-muted m-0">No TOC entries.</p>
                  ) : (
                    <ul className="space-y-1 m-0 p-0 list-none">
                      {tocItems.map((item: any, idx: number) => (
                        <li key={idx}>
                          <button
                            type="button"
                            onClick={() => epubRenditionRef.current?.display(item.href)}
                            className="w-full text-left text-xs text-text hover:text-indigo-600 hover:bg-muted/20 px-2 py-1 rounded truncate cursor-pointer"
                            title={item.label}
                          >
                            {item.label}
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="border-t border-border pt-3">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-muted mb-2">
                    Bookmarks ({bookmarks.length})
                  </div>
                  {bookmarks.length === 0 ? (
                    <p className="text-xs text-muted m-0">No bookmarks yet.</p>
                  ) : (
                    <ul className="space-y-1 m-0 p-0 list-none">
                      {bookmarks.map((bm) => (
                        <li key={bm.cfi} className="flex items-center justify-between gap-1">
                          <button
                            type="button"
                            onClick={() => epubRenditionRef.current?.display(bm.cfi)}
                            className="flex-1 text-left text-xs text-text hover:text-indigo-600 px-2 py-1 rounded truncate cursor-pointer"
                          >
                            {bm.label} ({bm.createdAt})
                          </button>
                          <button
                            type="button"
                            onClick={() => saveBookmarks(bookmarks.filter((b) => b.cfi !== bm.cfi))}
                            className="p-1 text-muted hover:text-rose-600 cursor-pointer"
                            title="Remove bookmark"
                          >
                            <Trash2 size={12} />
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </aside>
            )}

            <div className="flex-1 relative min-h-0">
              {epubLoading && (
                <div className="absolute inset-0 flex items-center justify-center bg-white/80 z-10 text-xs text-muted gap-2">
                  <Loader2 size={16} className="animate-spin" />
                  Loading EPUB...
                </div>
              )}
              {epubError && (
                <div className="p-4">
                  <div className="text-xs text-rose-600 bg-rose-50 border border-rose-200 rounded-lg px-4 py-3">
                    {epubError}
                  </div>
                </div>
              )}
              <div ref={epubContainerRef} className="w-full h-full" />
            </div>
          </div>
        </section>
      </div>
    </div>
  );
};

export default PostProdEpubCompareViewer;
