from django.urls import path

from . import views as v

urlpatterns = [
    path("options/", v.FinanceOptionsView.as_view(), name="finance-options"),
    path("accounts/", v.AccountListView.as_view(), name="finance-accounts"),
    path("accounts/<uuid:pk>/", v.AccountDetailView.as_view(), name="finance-account-detail"),
    path("periods/", v.FiscalPeriodListView.as_view(), name="finance-periods"),
    path("periods/<uuid:pk>/close/", v.FiscalPeriodCloseView.as_view(), name="finance-period-close"),
    path("posting-rules/", v.PostingRuleListView.as_view(), name="finance-posting-rules"),
    path("journals/", v.JournalListView.as_view(), name="finance-journals"),
    path("journals/<uuid:pk>/post/", v.JournalPostView.as_view(), name="finance-journal-post"),
    path("journals/<uuid:pk>/reverse/", v.JournalReverseView.as_view(), name="finance-journal-reverse"),
    path("sync/", v.LedgerSyncView.as_view(), name="finance-sync"),
    path("bank-statements/", v.BankStatementListView.as_view(), name="finance-bank-statements"),
    path("bank-statements/<uuid:pk>/match/", v.BankStatementMatchView.as_view(), name="finance-bank-match"),
    path("statements/trial-balance/", v.TrialBalanceView.as_view(), name="finance-trial-balance"),
    path("statements/pnl/", v.ProfitAndLossView.as_view(), name="finance-pnl"),
    path("statements/balance-sheet/", v.BalanceSheetView.as_view(), name="finance-balance-sheet"),
    path("gl-export/", v.GlExportView.as_view(), name="finance-gl-export"),
    path("doctor-share-rules/", v.DoctorShareRuleListView.as_view(), name="finance-doctor-share-rules"),
    path("doctor-payouts/", v.DoctorPayoutListView.as_view(), name="finance-doctor-payouts"),
    path("doctor-payouts/<uuid:pk>/approve/", v.DoctorPayoutApproveView.as_view(), name="finance-doctor-payout-approve"),
]
