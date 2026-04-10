# I Ching Panel Implementation To-Do

Nguon yeu cau: docs/2026-04-10-iching-panel-design.md
Ngay tao: 2026-04-10
Muc tieu: trien khai tab IQUE trong GUI de an que + phan tich song song Gemini/Grok theo nguc canh tran dau, thay the workflow script test_an_que khi van hanh GUI.

## Definition of Done tong

- [x] Co tab IQUE tren sidebar, dung vi tri truoc SIG.
- [x] Co panel IChingPanel hoat dong doc lap, khong pha vo tab hien co.
- [x] Co luong lay tran dau tu link Polymarket, cho chon doi can phan tich.
- [x] Nut An Que van chay khi khong co URL/khong chon doi (match_context rong).
- [x] Render day du anh que + bang Que Phai/Que Trai + bang V-S/T.S theo ket qua an_que.
- [x] Chay dong thoi 2 pipeline RAG: Gemini va Grok, co context tran dau trong moi step va synthesize.
- [x] Moi cot hien final_interpretation rieng va verdict YES/NO rieng.
- [x] Loi Gemini/Grok duoc xu ly doc lap, cot con lai van tiep tuc hoat dong.
- [x] scripts/test_an_que.py duoc giu nguyen, khong xoa.
- [x] Unit test + GUI test + wiring test pass theo checklist.

## Scope file du kien thay doi

- [x] src/gui/app.py
- [x] src/gui/__main__.py
- [x] src/gui/panels/__init__.py
- [x] src/gui/panels/iching.py (moi)
- [x] src/enrichment/grok_llm_adapter.py (moi)
- [x] tests/gui/test_iching_panel.py (moi)
- [x] tests/enrichment/test_grok_llm_adapter.py (moi)
- [x] tests/iching/test_match_aware_rag_chain.py (moi)
- [x] tests/gui/test_app_panel_order.py (moi hoac bo sung test wiring panel)

## Phase 0 - Chuan bi va baseline

- [x] Doc lai toan bo docs/2026-04-10-iching-panel-design.md va dong bo non-goals.
- [x] Xac nhan cac module can tai su dung tu scripts/test_an_que.py:
- [x] - prepare_hexagram
- [x] - an_que
- [x] - create_hexagram_image
- [x] - _render_result logic map bang du lieu
- [x] Chot convention tag prefix IQUE: iq_.
- [x] Chot naming file anh tam cho panel de tranh xung dot voi script stand-alone.
- [x] Chot default behavior khi thieu Gemini/Grok credential.

## Phase 1 - Wiring tab IQUE vao App

- [x] Cap nhat PANELS trong src/gui/app.py thanh:
- [x] - ["control", "tp", "iching", "manual_signal", "hedge", "pipeline", "paper"]
- [x] Them PANEL_LABELS["iching"] = "IQUE".
- [x] Import panel iching trong src/gui/__main__.py.
- [x] Dang ky PANEL_REGISTRY["iching"] voi dependency:
- [x] - bus
- [x] - gemini_client=iching_llm_client
- [x] - grok_client=shared_grok_client
- [x] - market_lookup=market_lookup
- [x] Cap nhat src/gui/panels/__init__.py de expose module iching.
- [x] Xac nhan switch panel qua lai giua IQUE va panel khac khong loi.

## Phase 2 - Tao GrokLLMAdapter

- [x] Tao file src/enrichment/grok_llm_adapter.py.
- [x] Implement class GrokLLMAdapter theo protocol LLMClient trong src/iching/rag/chain.py.
- [x] Them cache _model (resolve 1 lan, tai su dung cho cac call sau).
- [x] complete(prompt) goi chat_complete voi payload messages role=user.
- [x] Dam bao adapter khong them retry rieng (de tranh trung retry voi GrokClient).
- [x] Bo sung docstring ngan gon cho behavior cache model.

## Phase 3 - Tao Match-Aware RAG Chain

- [x] Trong src/gui/panels/iching.py, tao class noi bo _MatchAwareRAGChain(_NonStreamingRAGChain).
- [x] Them tham so match_context: str.
- [x] Override _build_prompt:
- [x] - Neu match_context rong: giu nguyen base prompt.
- [x] - Neu co context: prepend block "NGU CANH TRAN DAU".
- [x] Override _synthesize:
- [x] - Neu co context: prepend block context vao accumulated_context truoc khi synthesize.
- [x] Dam bao chain duoc khoi tao voi:
- [x] - knowledge_dir=_BETTING_KNOWLEDGE_DIR
- [x] - base_knowledge_dir=KNOWLEDGE_DIR
- [x] - allowed_step_ids=_CASINO_STEP_IDS

## Phase 4 - Skeleton IChingPanel va state management

- [x] Tao class IChingPanel(BasePanel) trong src/gui/panels/iching.py.
- [x] Constructor nhan dung dependencies theo design spec.
- [x] Khai bao state can thiet:
- [x] - current market/link data
- [x] - selected team
- [x] - current IChingResult
- [x] - texture/image path state
- [x] - running flags cho fetch market va analyze
- [x] - ket qua text/status tung cot Gemini/Grok
- [x] Them helper reset theo nhom:
- [x] - reset_match_section
- [x] - reset_hexagram_section
- [x] - reset_rag_section
- [x] Them helper update status text/color theo state.

## Phase 5 - Build UI: Tran dau + chon doi

- [x] Render input link + button Lay tran + status label.
- [x] Button Lay tran disabled khi input rong.
- [x] Validate link polymarket bang is_supported_polymarket_link truoc khi fetch.
- [x] Goi market_lookup de lay thong tin tran (home/away) tren background thread.
- [x] Render 2 checkbox doi bong va implement mutex:
- [x] - Chon A -> disable B
- [x] - Bo chon A -> enable lai B
- [x] Cho phep bo qua buoc lay tran (khong bat buoc de An Que).
- [x] Render context preview line trong section phan tich.

## Phase 6 - Build UI: Hexagram section

- [x] Render 2 cot Que Phai/Que Trai voi image 200x200 moi ben.
- [x] Khoi tao dynamic textures cho 2 anh trong panel.
- [x] Render label Nhat than, Nguyet lenh, Ngan.
- [x] Tao bang Que Phai voi cot:
- [x] - Hao / T.U / Luc Than / Can Chi / P.Than / T.K
- [x] Tao bang Que Trai voi cot:
- [x] - Luc Than / Can Chi / Luc Thu / T.K / Hao
- [x] Tao bang V-S Que Phai va V-S Que Trai:
- [x] - Can Chi / V-S / T.S-Ngay / T.S-Thang
- [x] Toan bo tag cua bang dung prefix iq_p_, iq_t_, iq_vsp_, iq_vst_.
- [x] Mac dinh an section nay truoc khi bam An Que lan dau.

## Phase 7 - Build UI: RAG result section 2 cot

- [x] Render section PHAN TICH voi 2 child_window scrollable doc lap:
- [x] - cot Gemini
- [x] - cot Grok
- [x] Them status line rieng cho moi cot.
- [x] Them verdict badge rieng cho moi cot (YES/NO/UNKNOWN).
- [x] Mac dinh an section nay truoc khi co ket qua an que.
- [x] Khi dang chay pipeline, hien loading state tung cot doc lap.

## Phase 8 - An Que flow va hexagram render

- [x] Callback nut An Que:
- [x] - khong block UI thread
- [x] - disabled button trong luc dang chay
- [x] - re-enable sau khi hoan tat/that bai
- [x] Goi prepare_hexagram -> lines/moving.
- [x] Goi an_que(lines, moving) -> IChingResult.
- [x] Render bang du lieu tu result vao cac widget iq_.
- [x] Tao anh Que Phai/Que Trai bang create_hexagram_image va nap vao texture.
- [x] Build match_context theo format:
- [x] - "Tran: {home} vs {away}. Doi phan tich: {selected_team}."
- [x] - Neu thieu input -> chuoi rong.
- [x] Sau khi co result, show section hexagram + section rag.

## Phase 9 - Dual pipeline Gemini + Grok

- [x] Tao method _run_dual_pipeline(result, match_context).
- [x] Khoi tao gemini_chain neu _gemini_client co san.
- [x] Khoi tao grok_chain neu _grok_client co san (qua GrokLLMAdapter).
- [x] Chay song song bang asyncio.gather(..., return_exceptions=True).
- [x] Thread model: threading.Thread(target=lambda: asyncio.run(...), daemon=True).
- [x] Ket qua moi chain render vao cot tuong ung.
- [x] Loi moi chain render rieng cot tuong ung, khong fail cot con lai.
- [x] Neu ca 2 client deu None:
- [x] - An Que van chay va render que
- [x] - Section RAG an hoac hien thong bao "chua cau hinh LLM" theo thiet ke.

## Phase 10 - Verdict YES/NO cho tung model

- [x] Sau khi co final_interpretation cua moi cot, goi them 1 prompt verdict.
- [x] Prompt verdict co chen match_context neu co.
- [x] Parse ket qua:
- [x] - contains YES -> YES
- [x] - nguoc lai -> NO
- [x] Mau verdict:
- [x] - YES xanh + "NEN DAT CUOC"
- [x] - NO do + "KHONG NEN DAT CUOC"
- [x] - Loi/timeout vang + "KHONG XAC DINH"

## Phase 11 - Error handling va UX safeguards

- [x] Link khong hop le -> status canh bao, khong goi fetch.
- [x] Fetch market fail -> status loi, giu nguyen state cu.
- [x] prepare_hexagram/an_que fail -> show loi va bo qua RAG.
- [x] Gemini fail -> cot Gemini hien loi mau do.
- [x] Grok fail -> cot Grok hien loi mau do.
- [x] Dam bao cac button disabled/enabled dung theo running state.
- [x] Khong de race condition khi user bam nhanh nhieu lan.

## Phase 12 - Test implementation

### Unit tests

- [x] tests/enrichment/test_grok_llm_adapter.py:
- [x] - test_complete_resolves_model_once_then_cache
- [x] - test_complete_forwards_prompt_to_chat_complete
- [x] tests/iching/test_match_aware_rag_chain.py:
- [x] - test_build_prompt_without_match_context_keeps_base_prompt
- [x] - test_build_prompt_with_match_context_prepends_block
- [x] - test_synthesize_with_match_context_prepends_context
- [x] - test_synthesize_without_match_context_keeps_original

### GUI tests

- [x] tests/gui/test_iching_panel.py:
- [x] - test_panel_build_smoke
- [x] - test_fetch_button_disabled_when_link_empty
- [x] - test_team_checkbox_mutex_behavior
- [x] - test_an_que_without_link_still_runs
- [x] - test_match_context_format_when_team_selected
- [x] - test_rag_columns_independent_error_render
- [x] - test_verdict_color_mapping_yes_no_unknown
- [x] - test_sections_hidden_until_first_run

### Wiring tests

- [x] Bo sung test panel order/label:
- [x] - app PANELS co iching truoc manual_signal
- [x] - PANEL_LABELS map iching -> IQUE
- [x] - __main__ co PANEL_REGISTRY["iching"]

## Phase 13 - Manual UAT checklist

- [ ] Tab IQUE xuat hien truoc SIG tren sidebar.
- [ ] Paste link hop le + bam Lay tran -> hien 2 doi bong.
- [ ] Checkbox doi bong mutex dung voi ca 2 huong thao tac.
- [ ] Bam An Que khi khong co link van cho ket qua que.
- [ ] Hien du anh + bang Que Phai/Trai + bang V-S day du.
- [ ] Co context line dung format khi da chon doi.
- [ ] Gemini va Grok deu tra text va verdict trong truong hop API OK.
- [ ] Tat 1 provider (vd Grok) -> Gemini van chay, Grok cot hien loi.
- [ ] Tat ca 2 provider -> panel van an que binh thuong, khong crash.
- [ ] Chuyen tab qua lai lien tuc khong mat state bat thuong/khong crash.

## Khong duoc lam (non-goals)

- [x] Khong sua logic IChingFilter dang dung cho production pipeline.
- [x] Khong bo sung betting mode selector trong IQUE.
- [x] Khong bo sung luu lich su que/excel/export.
- [x] Khong xoa scripts/test_an_que.py.
- [x] Khong them persistence moi cho panel state.

## Tieu chi nghiem thu cuoi

- [ ] Hoan tat checklist Phase 1 -> Phase 13.
- [ ] Test suite lien quan pass (unit + gui + wiring).
- [ ] Khong regression tren tab Control/TP/SIG/HEDGE/PAPER.
- [ ] Panel IQUE su dung duoc cho ca flow co context tran dau va flow an que thu cong khong context.
