# SmartWeb API

FastAPI service between the SmartWeb browser client (`web/`) and the SmartBank Oracle database.

The transpiled Delphi modules keep talking to Oracle exactly as the desktop application did (Direct
Oracle Access: `TOracleSession`, `TOracleDataSet`, `TOracleQuery`, `TOraclePackage`). Every database
round-trip is one of the **gateway** endpoints below; all business rules stay in the existing PL/SQL
packages — the API contains no banking logic.

| Endpoint | Delphi / DOA | What it does |
|---|---|---|
| `POST /api/logon` | `TOracleLogon` / `Session.LogOn` | Oracle connection with the user's own credentials → `sessionId` |
| `POST /api/query` | `TOracleDataSet.Open` | SELECT with bind variables; with `fetch` (datasets with `QueryAllRecords = False`) only the first rows and a `cursorId` |
| `POST /api/fetch`, `/close-cursor` | DOA incremental fetching | next rows of such a dataset (grid scrolled to the end, `Next` past the fetched rows, `Last`, `Locate`) |
| `POST /api/execute` | `TOracleQuery.Execute`, PL/SQL blocks | DML / blocks; variables are IN OUT |
| `POST /api/package` | `TOraclePackage.CallProcedure / Call…Function` | positional or named parameters; argument types read from `ALL_ARGUMENTS` (Delphi `TDateTime` → `DATE`, PL/SQL `BOOLEAN`); an empty `package` calls a schema-level procedure/function (TOraclePackage without PackageName) |
| `POST /api/apply-record` | dataset `Post` / `Delete` | insert/update/delete/lock on the updating table by `ROWID`, only changed columns |
| `POST /api/http` | `TIdHTTP` Get / Post / Put | the server makes the request, only to the hosts of `SB_HTTP_HOSTS` (none by default) |
| `POST /api/commit`, `/rollback`, `/savepoint` | `Session.Commit / Rollback / Savepoint` | transaction control (AutoCommit off, as before) |
| `GET /api/databases` | logon dialog | database aliases from `SB_DATABASES` |

Oracle errors come back as `{"errorCode": 1403, "message": "ORA-01403: …"}`, so `on E: EOracleError`
handlers in the Delphi code keep working. One web session = one Oracle connection (one user, one
transaction), like one desktop SmartBank.

**Swagger UI: `/api/docs`** (ReDoc `/api/redoc`, OpenAPI `/api/openapi.json`). Log on with
`/api/logon`, press *Authorize* and paste the `sessionId` as `X-SB-Session`.

## Modules

Besides the gateway, every module that is **API-ready** has its own Swagger section with what its code
uses — generated from the transpiled client by `tools/build_registry.py`:

- `GET /api/modules/{module}` — datasets (SQL, declared variables), package routines, statements
- `POST /api/modules/{module}/datasets/{dataset}` — open a dataset with its registered SQL
- `POST /api/modules/{module}/packages/{component}/{routine}` — call a routine the module calls

`GET /api/modules` lists all registry entries (161 menu modules, 21 dialogs, 109 run-time
packages, and *Common* — the shared `sboapi50` units) with `apiReady`. A module becomes ready when its
name is added to `smartweb_api/registry/ready.json` after its checks pass (see *Tests*).

| Module | Status |
|---|---|
| Common — shared SmartBank API units (sboapi50, 592 datasets, 75 packages) | ✅ ready |
| Accounts — Balans / Əməliyyat günü / Hesablar | ✅ ready |
| Customers — Balans / Müştərilər / Bankın müştəriləri (23 datasets; OPCust → SBREF, sb_custInfo named) | ✅ ready |
| XTaxes — Əlavə modullar / Ödənişlər və köçürmələr / Vergi ödənişləri (5 datasets; pg_pcustservice.get_vergul_tax, sb_taxs.report_tax) | ✅ ready |
| XOutAvalute — Əlavə modullar / Mühasibat və balans / Valyutalar (balansdankənar) (4 datasets; P_AVALUTE.add_avalute / upd_avalute, named, from OnApplyRecord) | ✅ ready |
| XProblemCreditMgr — Əlavə modullar / Kreditlər / Problemli kreditlərin idarə olunması (3 datasets, read-only; PrViewDSet reads dba_col_comments) | ✅ ready |
| Transactions — "Transaction manager" (menu item Əməliyyat günü / Əməliyyatlar removed; 22 datasets; SBREP.TrBuildQuery builds the grid SQL on the server; SB_COMPLEX_TRANSACTIONS; EXCHANGE_CALLBACK schema-level; saving through SB_TRANSACTION in Common) | ✅ ready |
| TransactionManager — Balans / Əməliyyat günü / Günün sənədləri (source Packages/TransactionManager_Mahmud_GoAm, the copy the bank runs: Daxil edən / Təsdiq edən / Yoxlayan columns, status icons, Verifikasiya (SB_TRANSACTION.CheckUserUpdate), Sığorta, GoAML; add / edit / delete / confirm / reject through SB_TRANSACTION; SB_COMPLEX_TRANSACTIONS.SetTransactions) | ✅ ready |
| Account — Balans / Əməliyyat günü / Yeni hesablar (23 datasets; SBOP.GenerateAccountNumber (Ctrl+H) / add_account / upd_account / close_account from OnApplyRecord; account turnover over a REF CURSOR, pkg_report.get_account_turnover) | ✅ ready |
| PaymentDecree — Balans / Əməliyyat günü / Ödəmə tapşırığı (16 datasets; sb_PaymentDecree.add_payment / update_payment / delete_payment, positional, DATE arguments typed from ALL_ARGUMENTS; archive) | ✅ ready |
| XCreditsMgrSB — Balans / Kreditlər / Kreditlərin idarə olunması (Creditsmgr.ocx from Packages/SB_Credit, as in the bank's SmartBank.ini: CM_ACTIVE list, CM_FIELDS_LIST columns, CM_ADMINISTRATION.getpluginid / pluginaccess; the list, its right-click menu and tool bar come from the CM*.ini plugin files in web/bin; every SB_Credit BPL package is built) | ✅ ready |
| CreditManager — Əlavə modullar / Kreditlər / Kredit menecer (CreditManager, SBCM_*) (new / edit contract via SBCM_Contract.Init / AddValue / NewContract / UpdateingContract; tranche, overdue, payment, prolongation, reserve; enable/disable calculation; percent converting; close contract(s) on the selected rows; SBCM shared units in Common) | ✅ ready |
| ContractCorrection — Balans / Kreditlər / Kreditlərdə düzəlişlər (grid edit of SBCM_Contract_Correction by ROWID, CommitOnPost; Qəbul = commit, İmtina = rollback) | ✅ ready |
| XCreditArchive — Balans / Kreditlər / Arxiv Kreditlər (Archive_Credit.ocx, as in the bank's SmartBank.ini; CMAr_* plugin packages) | ✅ ready |
| CreditsArchive — Əlavə modullar / Kreditlər / Kreditlərin arxivi (SBCM_*) (grid edit of TYPE# with pick list, CommitOnPost; Qəbul / İmtina) | ✅ ready |
| XImportService — Əlavə modullar / İdxal / İdxal xidməti (3 datasets; Excel import of sheet MESSAGES into XLS_TRANSACTIONS, read in the browser; XLS_PROCESSES.EmptyXLS_SalaryMessages / GetTransaction; F1 example file as .xlsx) | ✅ ready |
| DepositManager — Balans / Depozitlər / Depozitlərin idarə olunması (SBCM_CONTRACT.NewDeposit / UpdateDeposit; deposit money, withdrawal, capitalization; enable/disable calculation; percent converting; close deposit(s) on the selected rows; Excel export) | ✅ ready |
| DepositCorrection — Balans / Depozitlər / Depozitlərdə düzəlişlər (grid edit of SBCM_Contract_Correction by ROWID, CommitOnPost; Qəbul = commit; sort by column title) | ✅ ready |
| DepositsArchive — Balans / Depozitlər / Arxiv Depozitlər (read-only; filter, search, sort by title button; tranches / payments views; Excel exports) | ✅ ready |
| RollbackDay — Balans / Sistem servisi / Günün qaytarılması (SBSYS.rollback_day) | ✅ ready |
| BankInfo — Balans / Sistem servisi / Bank haqqında məlumat (BANKINFOES edit; logo / signature pictures into BLOB columns; additional info bankinfo_adif) | ✅ ready |
| RateManagement — Balans / Sistem servisi / Yeni Valyuta məzənnələri (temprate grid edit; SBRM.commit_new_rates / calc_rate_difference; recalculation; future rates; Exch_mgr.Ex_CourseRatesOper; session messages) | ✅ ready |
| ProfitClosing — Balans / Sistem servisi / Gəlir-zərərlərin bağlanması (SBSYS.close_day_profits + temporary transaction commit; CloseCoins) | ✅ ready |
| RepairNew — Balans / Sistem servisi / Arxiv Günə duzəliş (p_Correct.Main insert / delete; filter; search) | ✅ ready |
| CloseDay — Balans / Sistem servisi / Əməliyyat gününün bağlanması (SBSYS.close_day / calc_percent / calc_reserv; pre-close checks run the SQL stored in their table) | ✅ ready |
| QueryExporter — Balans / Sistem servisi / Sorğular (SB_Queries edit; runs the stored query with :begindat / :enddat; Excel export) | ✅ ready |
| PCustService — Balans / Müştərilər / Müştəri xidməti (PCustService.ocx, source Packages/PCustService2026; customers, relations, groups, accounts via SBOP; PG_PCustService; HMS/PEP checks: PG_PCustService.get_world_yoxlama, the result PDF (SynPdf TPdfDocumentGDI) is downloaded and opened) | ✅ ready |
| P_Customers — Balans / Müştərilər / Fiziki şəxslər üzrə əməliyyatlar (P_Customers.ocx; customer → accounts → day's operations of natural persons; PHYS_FS_CUSTOMERS.open_Account, SB_TRANSACTION, SB_COMPLEX_TRANSACTIONS; statements, memorial order) | ✅ ready |
| CustomerOperations — Balans / Müştərilər / Müştəri üzrə əməliyyatlar (155 datasets; SB_COMPLEX_TRANSACTIONS, SB_TRANSACTION, SBOP, customer_operations; confirm / cancel from the right-click menu) | ✅ ready |
| Avalute — Balans / Məlumatlar / Valyutalar (4 datasets; SB_avalute) | ✅ ready |
| BalanceRefEdit — Balans / Məlumatlar / Balans hesabları (7 datasets) | ✅ ready |
| RefEdit — Balans / Məlumatlar: nine reference lists (one form, the table name comes from the menu item) | ✅ ready |
| LastRates — Balans / Məlumatlar / Valyuta Məzənnələri (3 datasets, SBOP) | ✅ ready |
| AboutBanks — Balans / Məlumatlar / Banklar Haqqında Məlumat (4 datasets; "Fayli Qebul et" downloads www.cbar.az/bankinfonew/banks.xml through the API: needs `SB_HTTP_HOSTS=www.cbar.az`) | ✅ ready |
| CashSymbols — Balans / Məlumatlar / Kassa simvolu (SB_CashReport) | ✅ ready |
| TuningTransactions — Balans / Məlumatlar / Komissiya əməliyyatları (6 datasets; sb_complex_transactions) | ✅ ready |
| TuningAccZones — Balans / Məlumatlar / Balans bolgüləri (3 datasets) | ✅ ready |
| TuningAccTypes — Balans / Məlumatlar / Hesab növləri | ✅ ready |
| MainFacilities — Balans / Əsas vəsaitlər / Əsas vəsaitlərin idarə olunması (26 datasets; SB_MAIN_FACILITIES) | ✅ ready |
| LVPCSSManager — Balans / Beynalxalq köçürmələr / X.Ö.H.K.S (54 datasets; XS_CONTROL, SBOP) | ✅ ready |
| Administration — Balans / İdarəetmə / İdarəetmə (44 datasets; SB_ADM, SB_ACA) | ✅ ready |
| SessionMgr — Balans / İdarəetmə / Sesiyaların idarə olunması (9 datasets; SB_MSG) | ✅ ready |
| ExpertAnalys — Balans / Analiz / Ekspres Analiz (14 datasets, read-only) | ✅ ready |
| CustomersInformations — Balans / Analiz / Müştəri hesablarının Analizi (8 datasets, read-only) | ✅ ready |
| TransactionsReporter — Balans / Analiz / Günün sənədlərinin analizi (17 datasets) | ✅ ready |
| OutAccount — Balansdan kənar / Əməliyyat günü / Hesablar (17 datasets; OUT_SBOP; the units of out_account.dpr, not the older out_*.pas copies) | ✅ ready |
| OutTransactionManager — Balansdan kənar / Əməliyyat günü / Balansdankənar sənədlər (21 datasets; OUT_SB_TRANSACTION, OUT_SB_COMPLEX_TRANSACTIONS) | ✅ ready |
| CustomerOrder — Balansdan kənar / Müştərilər / Müştərinin sərəncamları (14 datasets; customer_orders) | ✅ ready |
| OutBalanceRefEdit — Balansdan kənar / Məlumatlar / Balansdankənar hesablar (2 datasets) | ✅ ready |
| OutTuningAccTypes — Balansdan kənar / Məlumatlar / Hesab növləri | ✅ ready |
| XGuarantee — Əlavə modullar / Kreditlər / Bank zəmanətlərinin idarə olunması (29 datasets; PG_Guar) | ✅ ready |
| XCalcRateAccount — Əlavə modullar / Kreditlər / Faiz hesablanması (11 datasets; CRA_CONTRACT, SB_ACA) | ✅ ready |
| XLawModule — Əlavə modullar / Kreditlər / Hüquq modulu (16 datasets; accepted_portfel, sb_aca) | ✅ ready |
| XCourtManager — Əlavə modullar / Kreditlər / Məhkəmə işləri (19 datasets; ct_control) | ✅ ready |
| XProblemCredits — Əlavə modullar / Kreditlər / Problemli kreditlər (23 datasets; SB_ACA, cm_folder) | ✅ ready |
| XAcceptedPortfel — Əlavə modullar / Kreditlər / Qəbul edilmiş portfel (opens; the transaction form reads dataset `sysdat`, which the Delphi source never opens; also needs its Excel template) | ⏸ waiting |
| XCreditsConstruction — Əlavə modullar / Kreditlər / Tikinti kreditlərinin idarə olunması (64 datasets; CC_GENERAL, SBOP) | ✅ ready |
| XDepositsMgr — Əlavə modullar / Depozitlər / Depozit menecer (9 datasets; sbcm_stored_programs) | ✅ ready |
| XDepositsMgrNew — Əlavə modullar / Depozitlər / Depozit menecer (yeni) (10 datasets; sb_aca, sbcm_stored_programs_new; filter panel: the source of `SBDM_Filter_new` is not in the repository) | ✅ ready |
| XSecurities — Əlavə modullar / Depozitlər / Qiymətli kağızlar (3 datasets; PG_EXPIRED_SECURITIES) | ✅ ready |
| XNewDepositsArchive — Əlavə modullar / Depozitlər / Yeni depozitlərin arxivi (9 datasets) | ✅ ready |
| XNewDeposits — Əlavə modullar / Depozitlər / Yeni depozitlərin idarə olunması (10 datasets; dm_stored_programs, sb_aca) | ✅ ready |
| XInvestment — Əlavə modullar / Depozitlər / İnvestisiyalar (4 datasets; ins_Investment) | ✅ ready |
| XAdif — Əlavə modullar / Ödənişlər və köçürmələr / ADİF ("Fayl yarat" reads field NAME, which the Delphi dataset does not define; to be compared with the desktop program) | ⏸ waiting |
| XAsanFinance — Əlavə modullar / Ödənişlər və köçürmələr / ASAN Finance (14 datasets; asan_transaction; needs `SB_HTTP_HOSTS`) | ✅ ready |
| XSwiftIntl — Əlavə modullar / Ödənişlər və köçürmələr / Beynəlxalq SWIFT (1 datasets) | ✅ ready |
| XBBPayings — Əlavə modullar / Ödənişlər və köçürmələr / Büdcə ödənişləri (3 datasets; Cable_Manager, SBOP) | ✅ ready |
| XExpress — Əlavə modullar / Ödənişlər və köçürmələr / Ekspres köçürmələr (122 datasets; EXPESS_OPERATIONS, SB_ACA, SB_CASHREPORT) | ✅ ready |
| XEmanatViews — Əlavə modullar / Ödənişlər və köçürmələr / Emanat ödənişlərinə baxış (6 datasets) | ✅ ready |
| XEmanet — Əlavə modullar / Ödənişlər və köçürmələr / Emanət ödənişləri (6 datasets; SB_Emanet) | ✅ ready |
| XPayments — Əlavə modullar / Ödənişlər və köçürmələr / Köçürmələr (4 datasets) | ✅ ready |
| XPbfTransactions — Əlavə modullar / Ödənişlər və köçürmələr / PBF əməliyyatları (27 datasets; PBF_TRANSACTION) | ✅ ready |
| XMoneyTransfers — Əlavə modullar / Ödənişlər və köçürmələr / Pul köçürmələri (4 datasets; SBOP) | ✅ ready |
| XSwiftManager — Əlavə modullar / Ödənişlər və köçürmələr / SWIFT menecer (IBAN) (111 datasets; cardufx, sb_aca, sw_main) | ✅ ready |
| XOnlinePayment — Əlavə modullar / Ödənişlər və köçürmələr / Terminal ödənişləri (8 datasets; terminalpayments) | ✅ ready |
| XTranceTransaction — Əlavə modullar / Ödənişlər və köçürmələr / Tranş əməliyyatları (5 datasets; SB_TRANSACTION, cm_tranche, webservispkg) | ✅ ready |
| XExchange — Əlavə modullar / Ödənişlər və köçürmələr / Valyuta mübadiləsi (70 datasets; EXCH_MGR, EXCH_TRANS, EX_ADM, SBOP) | ✅ ready |
| XWesternUnion — Əlavə modullar / Ödənişlər və köçürmələr / Western Union (10 datasets; WU_CONTROL) | ✅ ready |
| XSwiftClearing — Əlavə modullar / Ödənişlər və köçürmələr / Western Union / kliring (24 datasets; HOXPACK, SBOP) | ✅ ready |
| XAddXml — Əlavə modullar / Ödənişlər və köçürmələr / XML sənədlərin əlavə edilməsi (2 datasets) | ✅ ready |
| XPaymentViewer — Əlavə modullar / Ödənişlər və köçürmələr / Ödənişlərə baxış (4 datasets) | ✅ ready |
| XCards — Əlavə modullar / Kartlar / Plastik kartlar (AzeriCard) (128 datasets; card_commission_our_pos_onus, card_main, sb_aca) | ✅ ready |
| XRelatedPersons — Əlavə modullar / Müştərilər və uyğunluq / Banka aidiyyəti olan şəxslər (8 datasets) | ✅ ready |
| XGoAml — Əlavə modullar / Müştərilər və uyğunluq / GoAML xidməti (51 datasets; MMX, PG_PCustService, SB_ACA) | ✅ ready |
| XCustAnalysis — Əlavə modullar / Müştərilər və uyğunluq / Müştəri analizi (7 datasets) | ✅ ready |
| XBlackList — Əlavə modullar / Müştərilər və uyğunluq / Qara siyahı (23 datasets; PG_CUST_BLACK, SB_ACA; needs `SB_HTTP_HOSTS`) | ✅ ready |
| XThomson — Əlavə modullar / Müştərilər və uyğunluq / Thomson Reuters yoxlaması (3 datasets) | ✅ ready |
| XToksik — Əlavə modullar / Müştərilər və uyğunluq / Toksik aktivlər (0 datasets) | ✅ ready |
| XBalanceAnalys — Əlavə modullar / Mühasibat və balans / Balans analizi (12 datasets) | ✅ ready |
| XBudget — Əlavə modullar / Mühasibat və balans / Büdcənin idarə olunması (22 datasets; P_Articles) | ✅ ready |
| XRepair — Əlavə modullar / Mühasibat və balans / Günə düzəliş (13 datasets; p_correct) | ✅ ready |
| XOutRepair — Əlavə modullar / Mühasibat və balans / Günə düzəliş (balansdankənar) (15 datasets; Out_Correct) | ✅ ready |
| XAccBalanceCheck — Əlavə modullar / Mühasibat və balans / Hesab qalıqlarının yoxlanması (1 datasets) | ✅ ready |
| XResource — Əlavə modullar / Mühasibat və balans / Resurslar (3 datasets; mainresoursce) | ✅ ready |
| XSaldoEditor — Əlavə modullar / Mühasibat və balans / Saldo redaktoru (1 datasets) | ✅ ready |
| XOrder — Əlavə modullar / Mühasibat və balans / Sərəncam (6 datasets) | ✅ ready |
| XCountries — Əlavə modullar / Mühasibat və balans / Ölkələr (4 datasets) | ✅ ready |
| XCalendar — Əlavə modullar / Mühasibat və balans / İş günləri təqvimi (3 datasets; PG_CALENDAR) | ✅ ready |
| XProperties — Əlavə modullar / Mühasibat və balans / Əmlak (26 datasets; PG_PROPERTIES) | ✅ ready |
| XFixedAssets — Əlavə modullar / Mühasibat və balans / Əsas vəsaitlər (0 datasets) | ✅ ready |
| XMainResource — Əlavə modullar / Mühasibat və balans / Əsas vəsaitlər və resurslar (41 datasets; SB_MAIN_RESOURCE) | ✅ ready |
| XCcBuyers — Əlavə modullar / Tikinti və kommunal / Alıcılar (54 datasets; CC_GENERAL, SBOP, SB_COMPLEX_TRANSACTIONS, customer_operations) | ✅ ready |
| XCcBuildings2 — Əlavə modullar / Tikinti və kommunal / Binalar (4 datasets; cc_general) | ✅ ready |
| XCableCorrection — Əlavə modullar / Tikinti və kommunal / Kabel TV düzəlişləri (1 datasets) | ✅ ready |
| XCableManager — Əlavə modullar / Tikinti və kommunal / Kabel TV menecer (11 datasets; CABLE_MANAGER) | ✅ ready |
| XCableContracts — Əlavə modullar / Tikinti və kommunal / Kabel TV müqavilələri (8 datasets; CABLE_MANAGER) | ✅ ready |
| XCableSettings — Əlavə modullar / Tikinti və kommunal / Kabel TV parametrləri (11 datasets; CABLE_SETTINGS) | ✅ ready |
| XCcCashOp — Əlavə modullar / Tikinti və kommunal / Kassa əməliyyatları (9 datasets; CC_GENERAL) | ✅ ready |
| XCcBuilding — Əlavə modullar / Tikinti və kommunal / Tikinti obyektləri (4 datasets; cc_general) | ✅ ready |
| XExcelImport — Əlavə modullar / İdxal / Excel-dən idxal (6 datasets; excelpkg) | ✅ ready |
| XOutExcelImport — Əlavə modullar / İdxal / Excel-dən idxal (balansdankənar) (2 datasets; excelpkg) | ✅ ready |
| XQkImport — Əlavə modullar / İdxal / QK idxalı (7 datasets; qk_accsettings) | ✅ ready |
| XSimCorp — Əlavə modullar / İdxal / SimCorp (2 datasets; pg_simcorp) | ✅ ready |
| XTickets — Əlavə modullar / İdarəetmə / Biletlər (9 datasets; TM_MANAGE) | ✅ ready |
| XBusinessProcesses — Əlavə modullar / İdarəetmə / Biznes proseslərin quraşdırılması (17 datasets) | ✅ ready |
| XPutyovka — Əlavə modullar / İdarəetmə / Putyovkalar (2 datasets) | ✅ ready |
| XSbLogs — Əlavə modullar / İdarəetmə / Sistem jurnalları (2 datasets; SB_ADM) | ✅ ready |
| XTranslator — Əlavə modullar / İdarəetmə / Tərcüməçi (1 datasets; SL_CONTROL) | ✅ ready |
| XUniversalSettings — Əlavə modullar / İdarəetmə / Universal parametrlər (6 datasets) | ✅ ready |
| XAdmLogs — Əlavə modullar / İdarəetmə / İnzibati jurnallar (10 datasets; SB_ADM) | ✅ ready |
| XCreditsMgr — Əlavə modullar / Kreditlər / Kreditlər (sadə menecer) (the form is empty in the Delphi source (XCreditsMgrSB is the one in use)) | ⏸ waiting |
| XCcBuyers2 — Əlavə modullar / Tikinti və kommunal / Alıcılar (yeni) (the form is empty in the Delphi source) | ⏸ waiting |
| XFinancePro — Əlavə modullar / Mühasibat və balans / Maliyyə (the form is empty in the Delphi source) | ⏸ waiting |
| XUserManager — Əlavə modullar / İdarəetmə / İstifadəçilərin idarə olunması (almost empty form, nothing to check) | ⏸ waiting |
| XFullImport — Əlavə modullar / İdxal / Tam idxal (file import, not exercised yet) | ⏸ waiting |
| XCallBack — Əlavə modullar / Ödənişlər və köçürmələr / Geri çağırılan əməliyyatlar (opens; its actions not exercised yet) | ⏸ waiting |
| XRatesViewer — Əlavə modullar / Mühasibat və balans / Məzənnələrə baxış (opens; its actions not exercised yet) | ⏸ waiting |
| XEnforcement — Əlavə modullar / Kreditlər / İcra işlərinin idarə olunması (the source never creates its data module: no data, "Yenilə" fails) | ⏸ waiting |
| XGuaranty — Əlavə modullar / Kreditlər / Zəmanətlər (column list comes from the bank's table, to be checked on the real database) | ⏸ waiting |
| XCustomersOrders — Əlavə modullar / Müştərilər və uyğunluq / Müştərilərin sərəncamları (the order form opens dataset BankM before its SQL is set; to be compared with the desktop program) | ⏸ waiting |
| XOnlineCourt — Əlavə modullar / Kreditlər / Onlayn məhkəmə idarəetməsi (court service: needs SB_HTTP_HOSTS and a test with the real service) | ⏸ waiting |
| XPlatformSif — Əlavə modullar / Ödənişlər və köçürmələr / SİF platforması (needs SB_HTTP_HOSTS and a test with the real service) | ⏸ waiting |
| XMasterBook — Əlavə modullar / Mühasibat və balans / Baş kitab (report (on hold)) | ⏸ waiting |
| XPrudensial — Əlavə modullar / Müştərilər və uyğunluq / Prudensial normativlər (report (on hold)) | ⏸ waiting |
| BackupCreator — Balans / Sistem servisi / Məlumatın arxivləşdirilməsi (runs Oracle `exp` on the user's PC — not possible in a browser; needs a server-side export decision) | ⏸ waiting |
| P_CMArFilter — credit window (12 datasets) | ✅ ready |
| P_CMAr_Conclusion — credit window (48 datasets; CM_ADMINISTRATION, CM_COMMON, CM_CREDIT) | ✅ ready |
| P_CMAr_Guarantee — credit window (17 datasets; CM_Credit) | ✅ ready |
| P_CMAr_Payment — credit window (13 datasets; CM_PAYMENT, CM_SCHEDULE, CM_UTILS, sbutil) | ✅ ready |
| P_CMAr_Schedule — credit window (9 datasets; CM_ADMINISTRATION, CM_SCHEDULE) | ✅ ready |
| P_CMAr_Search — credit window (1 datasets) | ✅ ready |
| P_CMFilter — credit window (14 datasets) | ✅ ready |
| P_CMSYSTEM — credit window (0 datasets) | ✅ ready |
| P_CM_ADM — credit window (21 datasets; CM_ADMINISTRATION) | ✅ ready |
| P_CM_AEBeforeOneDay — credit window (6 datasets) | ✅ ready |
| P_CM_Activate — credit window (2 datasets; CM_ACTIVATION) | ✅ ready |
| P_CM_AdvancedInfo — credit window (2 datasets; CM_CREDIT) | ✅ ready |
| P_CM_Analysofcustomers_2 — credit window (24 datasets; p_business_proc, sb_transaction) | ✅ ready |
| P_CM_AutoExpires — credit window (19 datasets; CM_AUTO_EXPIRE) | ✅ ready |
| P_CM_AutoExpiresAll_2 — credit window (13 datasets) | ✅ ready |
| P_CM_AutoPayment — credit window (1 datasets; CM_PAYMENT) | ✅ ready |
| P_CM_BUSINESS_PLAN — credit window (16 datasets; CM_AKF) | ✅ ready |
| P_CM_Bali_Src — credit window (3 datasets) | ✅ ready |
| P_CM_CORR_Trch_Pay — credit window (2 datasets; CM_CORR_TRCH_PAY) | ✅ ready |
| P_CM_CalcIntOB — credit window (2 datasets; CM_CALCINOUTBALANCE) | ✅ ready |
| P_CM_Conclusion — credit window (50 datasets; CM_ADMINISTRATION, CM_COMMON, CM_CREDIT) | ✅ ready |
| P_CM_Control — credit window (4 datasets) | ✅ ready |
| P_CM_Corrector — credit window (2 datasets) | ✅ ready |
| P_CM_CorrectorCardPer — credit window (4 datasets) | ✅ ready |
| P_CM_CreditCardSettings — credit window (5 datasets; cm_cards) | ✅ ready |
| P_CM_CreditControl — credit window (1 datasets; CM_CREDIT) | ✅ ready |
| P_CM_Credit_Types — credit window (3 datasets) | ✅ ready |
| P_CM_Customer — credit window (9 datasets; cm_credit) | ✅ ready |
| P_CM_Custominformesin — credit window (9 datasets; cm_ak_reports) | ✅ ready |
| P_CM_Custsoccategories — credit window (1 datasets) | ✅ ready |
| P_CM_DECA — credit window (15 datasets) | ✅ ready |
| P_CM_DefIntCalc — credit window (2 datasets; CM_CREDIT) | ✅ ready |
| P_CM_Expire — credit window (5 datasets; CM_EXPIRE) | ✅ ready |
| P_CM_FinishPeriodCredits — credit window (11 datasets) | ✅ ready |
| P_CM_Fizler — credit window (1 datasets) | ✅ ready |
| P_CM_FolderPlace — credit window (33 datasets; CM_ADMINISTRATION, cm_folder) | ✅ ready |
| P_CM_IP — credit window (14 datasets; CM_IP) | ✅ ready |
| P_CM_IP2YM — credit window (2 datasets; cm_im2ym) | ✅ ready |
| P_CM_IP_SETTINGS — credit window (runs the queries stored in the table `ip_settings`; to be checked on the real database) | ⏸ waiting |
| P_CM_IP_Schedule — credit window (7 datasets; CM_IP_SCHEDULE) | ✅ ready |
| P_CM_ImportPayments — credit window (2 datasets; cm_agro_pay) | ✅ ready |
| P_CM_InfoOfIntOutB — credit window (2 datasets; CM_RETURN_INT_OB) | ✅ ready |
| P_CM_IntPlaceOB — credit window (9 datasets; CM_INT_PLACEOUTBALANCE) | ✅ ready |
| P_CM_InterestCalculation — credit window (14 datasets; CM_CALCULATOR) | ✅ ready |
| P_CM_InterestProg — credit window (3 datasets) | ✅ ready |
| P_CM_LazyTransactions — credit window (2 datasets; CM_DIFFERENCE_TRANSACTIONS) | ✅ ready |
| P_CM_Message — credit window (10 datasets) | ✅ ready |
| P_CM_MonthsPay — credit window (5 datasets; CM_UNVERSAL) | ✅ ready |
| P_CM_N2SD — credit window (6 datasets; CM_N3_SD) | ✅ ready |
| P_CM_N3SD — credit window (8 datasets; CM_N3_SD) | ✅ ready |
| P_CM_NOTES — credit window (2 datasets; cm_credit) | ✅ ready |
| P_CM_PayGrantAmt — credit window (4 datasets; CM_PAYMENTGRANT) | ✅ ready |
| P_CM_Payment — credit window (13 datasets; CM_PAYMENT, CM_SCHEDULE, CM_UTILS, sbutil) | ✅ ready |
| P_CM_PaymentScheduleRep — credit window (5 datasets; CM_SCHEDULE) | ✅ ready |
| P_CM_PenatltySettings — credit window (5 datasets; cm_setup) | ✅ ready |
| P_CM_PledgsSorts — credit window (1 datasets) | ✅ ready |
| P_CM_PortFel_Filials — credit window (3 datasets; CM_AK_REPORTS) | ✅ ready |
| P_CM_Portfel_2 — credit window (14 datasets) | ✅ ready |
| P_CM_Portokol — credit window (5 datasets; CM_COMMON) | ✅ ready |
| P_CM_Prolongation — credit window (7 datasets; CM_PROLONGATION, CM_TRANCHE) | ✅ ready |
| P_CM_RC_All — credit window (1 datasets; CM_RESERVE_COUNT_NEW) | ✅ ready |
| P_CM_RETIL — credit window (22 datasets; CM_COMMON, cm_rtl) | ✅ ready |
| P_CM_RETSETTING — credit window (30 datasets) | ✅ ready |
| P_CM_ReReserves — credit window (0 datasets; cm_reserve_contr) | ✅ ready |
| P_CM_ReestrInfo — credit window (5 datasets) | ✅ ready |
| P_CM_ReserveInf — credit window (7 datasets) | ✅ ready |
| P_CM_Reserve_CN — credit window (0 datasets; CM_RESERVE_COUNT_NEW) | ✅ ready |
| P_CM_Reserves — credit window (1 datasets; CM_RESERVE_CONTR) | ✅ ready |
| P_CM_RtlLizinq — credit window (2 datasets; cm_credit) | ✅ ready |
| P_CM_SETUP — credit window (39 datasets; CM_SETUP) | ✅ ready |
| P_CM_Schedule — credit window (9 datasets; CM_ADMINISTRATION, CM_SCHEDULE) | ✅ ready |
| P_CM_SdNew — credit window (8 datasets; CM_SD) | ✅ ready |
| P_CM_Search — credit window (1 datasets) | ✅ ready |
| P_CM_SelDate — credit window (1 datasets) | ✅ ready |
| P_CM_StartReserve — credit window (0 datasets; CM_RESERVE_REFRESH) | ✅ ready |
| P_CM_Tranche — credit window (9 datasets; CM_TRANCHE, sbutil) | ✅ ready |
| P_CM_TrancheCreditCards — credit window (4 datasets; CM_CARDS) | ✅ ready |
| P_CM_TurningAccounts — credit window (5 datasets) | ✅ ready |
| P_CM_ip_export — credit window (16 datasets) | ✅ ready |
| P_CM_noteMCB — credit window (10 datasets; cm_credit) | ✅ ready |
| P_CM_onclusion — credit window (51 datasets; CM_ADMINISTRATION, CM_COMMON, CM_CREDIT) | ✅ ready |
| P_CM_pledge_guarantor — credit window (2 datasets) | ✅ ready |
| P_CRA_ExtractMoney — credit window (4 datasets; cra_contract, sbop) | ✅ ready |
| P_CU_Conclusion — credit window (62 datasets; CM_ADMINISTRATION, CM_COMMON, CM_CREDIT) | ✅ ready |
| P_CU_Payment — credit window (13 datasets; CM_PAYMENT, CM_SCHEDULE, CM_UTILS, sbutil) | ✅ ready |
| P_CU_Paymentcompany — credit window (13 datasets; CM_PAYMENT, CM_SCHEDULE, CM_UTILS, sbutil) | ✅ ready |
| P_CU_Schedule — credit window (7 datasets; CM_ADMINISTRATION, CM_SCHEDULE) | ✅ ready |
| P_Cm_AutoReserve_Settings — credit window (10 datasets) | ✅ ready |
| P_Cm_Guarantee — credit window (9 datasets; CM_Credit) | ✅ ready |
| P_Cm_Guarantee_2 — credit window (9 datasets; CM_Credit) | ✅ ready |
| P_cm_Intcorrection — credit window (3 datasets) | ✅ ready |
| P_cm_activits — credit window (10 datasets; CM_SETUP) | ✅ ready |
| P_cm_bankset — credit window (1 datasets) | ✅ ready |
| P_cm_inttrance — credit window (8 datasets; CM_CALCULATOR) | ✅ ready |
| P_cm_obl — credit window (2 datasets; cm_obl) | ✅ ready |
| P_cm_restr — credit window (2 datasets; CM_CREDIT) | ✅ ready |
| P_CM_Analysofcustomers — credit window (opened only from XGuaranty, which is waiting) | ⏸ waiting |
| P_CM_AutoExpiresAll — credit window (opened only from XGuaranty, which is waiting) | ⏸ waiting |
| P_CM_Portfel — credit window (opened only from XGuaranty, which is waiting) | ⏸ waiting |
| P_CR_Conclusion — credit window (opened only from XGuaranty, which is waiting) | ⏸ waiting |
| P_CM_DailyOper — credit window (reads dataset `odstime`, which the Delphi source never opens) | ⏸ waiting |
| P_CMCrdFilter — credit window ("Ləğv et" uses a panel the Delphi source no longer sets (its assignment is commented out)) | ⏸ waiting |
| P_NewDepositsApplyMoney — deposit window (6 datasets; dm_credit_tranches, sb_aca) | ✅ ready |
| P_NewDepositsApplyMoneyArchive — deposit window (4 datasets; dm_credit_tranches, sb_aca) | ✅ ready |
| P_NewDepositsBalanceSettings — deposit window (4 datasets) | ✅ ready |
| P_NewDepositsCapitalize — deposit window (3 datasets; dm_payment, sb_aca) | ✅ ready |
| P_NewDepositsContract — deposit window (15 datasets; dm_contract) | ✅ ready |
| P_NewDepositsControl — deposit window (3 datasets; dm_control) | ✅ ready |
| P_NewDepositsExtractMoney — deposit window (4 datasets; dm_payment, sb_aca) | ✅ ready |
| P_NewDepositsExtractMoneyArchive — deposit window (4 datasets; dm_payment, sb_aca) | ✅ ready |
| P_NewDepositsFilter — deposit window (7 datasets) | ✅ ready |
| P_NewDepositsLogs — deposit window (3 datasets) | ✅ ready |
| P_NewDepositsPercentConverting — deposit window (7 datasets; dm_calculator) | ✅ ready |
| P_NewDepositsPercentSettings — deposit window (10 datasets; PieceSofWriting, dm_percent_converting, sb_aca) | ✅ ready |
| P_NewDepositsProlongation — deposit window (2 datasets; dm_prolongation, sb_aca) | ✅ ready |
| P_NewDepositsSettings — deposit window (12 datasets; DM_RPDEPOSITORY, dm_stored_programs, sbcm_rpdepository_new) | ✅ ready |
| P_NewDepositsShedule — deposit window (4 datasets; DM_PAYMENT_SCHEDULES, dm_calculator, dm_stored_programs) | ✅ ready |
| P_NewDepositsUntimelyEtMoney — deposit window (3 datasets; dm_payment) | ✅ ready |
| P_SBDM_ApplyMoney — deposit window (4 datasets; sbcm_credit_tranches) | ✅ ready |
| P_SBDM_ApplyMoney_new — deposit window (4 datasets; sb_aca, sbcm_credit_tranches_new) | ✅ ready |
| P_SBDM_Capitalize — deposit window (2 datasets; sbcm_payment) | ✅ ready |
| P_SBDM_Capitalize_new — deposit window (2 datasets; sb_aca, sbcm_payment_new) | ✅ ready |
| P_SBDM_Contract — deposit window (15 datasets; sbcm_contract) | ✅ ready |
| P_SBDM_Contract_new — deposit window (17 datasets; sbcm_contract_new) | ✅ ready |
| P_SBDM_Control — deposit window (3 datasets; SBCM_CONTROL) | ✅ ready |
| P_SBDM_ExtractMoney — deposit window (4 datasets; sbcm_payment) | ✅ ready |
| P_SBDM_ExtractMoney_new — deposit window (4 datasets; sb_aca, sbcm_payment_new) | ✅ ready |
| P_SBDM_Filter — deposit window (7 datasets) | ✅ ready |
| P_SBDM_PartialPayment_new — deposit window (6 datasets; sb_aca, sbcm_payment_new) | ✅ ready |
| P_SBDM_PercentChange — deposit window (1 datasets; sbcm_credit_tranches) | ✅ ready |
| P_SBDM_PercentConverting — deposit window (7 datasets; sbcm_percent_converting) | ✅ ready |
| P_SBDM_PercentSettings — deposit window (6 datasets) | ✅ ready |
| P_SBDM_PercentSettings_new — deposit window (8 datasets; sb_aca, sbcm_percent_converting_new) | ✅ ready |
| P_SBDM_Prognoz — deposit window (4 datasets) | ✅ ready |
| P_SBDM_Prolongation — deposit window (2 datasets; sbcm_prolongation) | ✅ ready |
| P_SBDM_Prolongation_new — deposit window (2 datasets; sb_aca, sbcm_prolongation_new) | ✅ ready |
| P_SBDM_Settings — deposit window (14 datasets; SBCM_RPDEPOSITORY, sbcm_rpdepository) | ✅ ready |
| P_SBDM_Settings_new — deposit window (14 datasets; SBCM_RPDEPOSITORY_new, sbcm_rpdepository_new) | ✅ ready |
| P_SBDM_TaxPayments — deposit window (2 datasets) | ✅ ready |
| P_SBDM_TransactionViewer_2 — deposit window (a second copy; the only call to it is commented out in the Delphi source) | ⏸ waiting |
| P_SBDM_UntimelyEtMoney — deposit window (3 datasets; sbcm_payment) | ✅ ready |
| P_SBDM_UntimelyEtMoney_new — deposit window (3 datasets; sbcm_payment_new) | ✅ ready |
| P_Sbdm_Shedule_new — deposit window (4 datasets; SBCM_PAYMENT_SCHEDULE1_new, sbcm_percent_converting_new) | ✅ ready |
| P_SBDM_TransactionViewer — deposit window (10 datasets) | ✅ ready |
| P_CM_CardPercentViewer — credit window (4 datasets) | ✅ ready |
| P_CM_CreditArchViewer — credit window (1 datasets) | ✅ ready |
| P_SBDM_DepozitAccSettings_new — deposit window (the form is empty in the Delphi source) | ⏸ waiting |
| P_Guarantee — window (8 datasets; CM_GUARANTE) | ✅ ready |
| P_Investisiya_Contracts — investment window (13 datasets) | ✅ ready |
| P_Investisiya_settings — investment window (4 datasets) | ✅ ready |
| P_Investment_Transaction — investment window (7 datasets; ins_investment) | ✅ ready |
| P_Investment_payment — investment window (8 datasets; ins_investment) | ✅ ready |
| P_NominalCustomers — window (35 datasets; PG_PCustService) | ✅ ready |
| P_Open_account — window (3 datasets) | ✅ ready |
| P_PcustXohks — window (28 datasets; SBOP, SB_ACA, XS_CONTROL) | ✅ ready |
| P_TransInfoPack — window (13 datasets) | ✅ ready |
| P_Sb_General — window (151 datasets; MMX, PG_PCustService, P_Business_Proc, SBOP) | ✅ ready |
| P_InvestmentPercentConverting — window (the table of the form has no data source in the Delphi source) | ⏸ waiting |
| P_Ferid — window (nothing in the program opens it) | ⏸ waiting |
| all others | gateway works; own Swagger section pending |

The web client uses the gateway for **every** module already; the per-module sections document and
check each module one by one.

### HTTP requests of the forms

A few forms call other servers (the Central Bank's list, the court, ASAN and HMS services). A browser cannot, so the
API makes these requests — only to the hosts listed in `SB_HTTP_HOSTS` (`host` for ports 80 and 443, or
`host:port`), because every logged-on user could otherwise reach whatever the server can reach:

    SB_HTTP_HOSTS=www.cbar.az,prod.asanfinance.gov.az,10.0.0.5:5000

A host that is not listed gives the form the "Connection refused" error of Indy, with the missing `host:port` in it.
Redirects are followed only to listed hosts. `SB_HTTP_USE_PROXY=1` sends the requests through the server's proxy.

### Session date format

At logon the API runs `alter session set NLS_DATE_FORMAT = 'DD.MM.YYYY'` (`SB_NLS_DATE_FORMAT`, empty =
Oracle default), as the desktop clients had it from their NLS settings. Delphi code that passes dates as
text depends on it, e.g. Vergi ödənişləri: `sys_date between :begin_dat` with `BEGIN_DAT` declared as a
string and filled with `FormatDateTime('DD/MM/YYYY', …)`. Date variables given as text are read day-first
(`29.10.2026`, `29/10/2026`). `SB_NLS_NUMERIC_CHARACTERS` is available too.

### Substitution variables

DOA `otSubst` variables (`order by :Title`, `and cust_type :Cond`) are spliced into the SQL text, not
bound — as in the desktop application. On the module endpoints their value may contain column names,
numbers, operators, lists and quoted literals, but no statement keywords, comments or `;`. An empty value
drops a preceding `ORDER BY` / `GROUP BY` (the first open of a grid before any sort is chosen).

### Partitions on views

Some Delphi SQL names a partition: `FROM ACCOUNT PARTITION ( ACTIVACC )`. Where the login user's ACCOUNT is a view,
Oracle answers ORA-14109; the API then replaces the partition by its definition (`ACTIVACC` = `CLOSE_DAT` empty or
≥ 01.01.2100, `CLOSEACC`, OPERKURS `TODAY` …, see `gateway.PARTITIONS`) and does so for the rest of the session.

### Two users editing the same record

The desktop's `LockingMode = lmCheckImmediate` locked and compared a record when editing began. Here it happens
when the record is **saved** (a page left open must not keep a row lock): the API locks the row (`for update
nowait`), compares the changed columns with what the user saw and refuses the save when another user changed,
deleted or locked the record. Not compared: computed select columns, LOBs, datasets with `lmNone`. Views that
cannot be locked are compared only.

### Sessions

Exit, closing or reloading the page rolls back and closes the Oracle session. Sessions that disappear without
this are closed after `SB_SESSION_TIMEOUT` idle minutes, checked every minute; a running statement counts as use.

### Slow statements

Statements slower than `SB_SLOW_MS` (default 2000 ms) go to `logs/slow-sql.log` with user, component, time and rows.
With Docker: `docker compose exec api tail -n 50 /app/logs/slow-sql.log`.

### Statement allow-list

`SB_ALLOWLIST=audit` (default) accepts every statement and writes those not found in the registry to
`logs/unknown-sql.log` (statements the Delphi code builds at run time — filters, sort orders). After a
test period, copy the reviewed statements into `smartweb_api/registry/approved.sql` (separated by a line
with `/`) and switch to `enforce`: then only registered statements run, optionally followed by
filters and sorting (no further tables, sub-selects or `UNION`). Package calls and record posts are checked too;
additional routines are approved with a line `call PACKAGE.ROUTINE` in `approved.sql`.

## Run

Python 3.12 or newer (tested with 3.13). python-oracledb works without Oracle Client for Oracle 12.1+;
for Oracle 11g set `SB_ORACLE_CLIENT_LIB` to an Instant Client folder.

```bash
cd api
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env              # set SB_DATABASES
.venv/bin/uvicorn smartweb_api.main:app --host 127.0.0.1 --port 8000
```

Run **one worker process**: sessions (Oracle connections) live in the process.

### With Docker (simplest)

`docker compose up -d --build` in the repository root starts this API and the web app together
(see `docker-compose.yml`; settings come from `api/.env`). Oracle 11g needs Instant Client in the image.

### On 192.168.2.93 together with the web app (port 8086), without Docker

```bash
cd /opt/smartweb && git pull
# API
cd api && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && cp -n .env.example .env
nano .env                                             # SB_DATABASES={"PDBNBC": "<oracle-host>:1521/PDBNBC"}
sudo cp deploy/smartweb-api.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now smartweb-api
# web app in HTTP mode, forwarding /api to the API
cd ../web && npm ci && VITE_API_MODE=http VITE_API_URL=/api npm run build
sudo systemctl edit smartweb      # [Service]  Environment=API_TARGET=http://127.0.0.1:8000
sudo systemctl restart smartweb
```

Open http://192.168.2.93:8086 (log on with an Oracle user) and http://192.168.2.93:8086/api/docs.
Windows: `deploy\start-api.bat`, and `set API_TARGET=http://127.0.0.1:8000` before
`web\deploy\start-smartweb.bat`. Docker: see `Dockerfile`.

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q tests
```

The tests use a fake python-oracledb connection (`tests/fake_oracle.py`) that records every statement
and bind: gateway semantics (binds, types, DOA DML, package calls, transactions, errors) and, for each
API-ready module, every dataset and package routine of its registry.

`python -m tests.synthetic_db` starts the API with a driver that answers any SELECT with three rows
shaped from its select list — for running the web client end to end without a database
(`VITE_API_MODE=http` build behind `server.mjs` with `API_TARGET=http://127.0.0.1:8000`).

## Registry

```bash
python3 web/tools/build.py          # after Delphi changes: regenerate the client
python3 api/tools/build_registry.py # then the API registry
```
