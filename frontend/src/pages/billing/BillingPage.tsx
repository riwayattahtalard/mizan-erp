import React from 'react'
import { Routes, Route, Outlet } from 'react-router-dom'

import BillingDashboard from './components/BillingDashboard'
import InvoicesList from './components/InvoicesList'
import InvoiceForm from './components/InvoiceForm'
import InvoiceDetail from './components/InvoiceDetail'
import SalesOrdersList from './components/SalesOrdersList'
import SalesOrderForm from './components/SalesOrderForm'
import SalesOrderDetail from './components/SalesOrderDetail'
import RecurringInvoicesList from './components/RecurringInvoicesList'
import DeliveryNotesList from './components/DeliveryNotesList'
import PaymentsList from './components/PaymentsList'
import PaymentForm from './components/PaymentForm'
import BillingSettings from './components/BillingSettings'
import EInvoiceSettings from './components/EInvoiceSettings'
import EInvoiceDigigoReturn from './components/EInvoiceDigigoReturn'
import { BillingTabs } from './components/ui'

// Shell des pages principales : sous-navigation par onglets + contenu.
const BillingShell: React.FC = () => (
  <div className="space-y-6">
    <BillingTabs />
    <Outlet />
  </div>
)

const BillingPage: React.FC = () => {
  return (
    <Routes>
      {/* Pages principales avec la sous-navigation par onglets */}
      <Route element={<BillingShell />}>
        <Route index element={<BillingDashboard />} />
        <Route path="sales-orders" element={<SalesOrdersList />} />
        <Route path="invoices" element={<InvoicesList />} />
        <Route path="recurring" element={<RecurringInvoicesList />} />
        <Route path="delivery-notes" element={<DeliveryNotesList />} />
        <Route path="payments" element={<PaymentsList />} />
        <Route path="settings" element={<BillingSettings />} />
        <Route path="settings/einvoice" element={<EInvoiceSettings />} />
      </Route>

      {/* Retour de la signature à distance DigiGo (URL enregistrée chez TunTrust) */}
      <Route path="einvoice/digigo" element={<EInvoiceDigigoReturn />} />

      {/* Formulaires & détails (plein écran, sans onglets) */}
      <Route path="sales-orders/new" element={<SalesOrderForm />} />
      <Route path="sales-orders/:id" element={<SalesOrderDetail />} />
      <Route path="sales-orders/:id/edit" element={<SalesOrderForm />} />

      <Route path="invoices/new" element={<InvoiceForm />} />
      <Route path="invoices/:id" element={<InvoiceDetail />} />
      <Route path="invoices/:id/edit" element={<InvoiceForm />} />

      <Route path="payments/new" element={<PaymentForm />} />
      <Route path="payments/:id/edit" element={<PaymentForm />} />
    </Routes>
  )
}

export default BillingPage