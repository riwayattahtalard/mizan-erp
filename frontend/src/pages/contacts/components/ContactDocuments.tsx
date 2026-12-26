import React, { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-hot-toast'
import { FileText, Image as ImageIcon, Upload, Eye, Download, Trash2, Paperclip } from 'lucide-react'

import { apiService } from '../../../services/api'
import Button from '../../../components/ui/Button'
import LoadingSpinner from '../../../components/ui/LoadingSpinner'
import { formatDate } from '../../../utils/date'

const DOC_TYPE_VALUES = ['contract', 'id_document', 'certificate', 'invoice', 'quote', 'other']

const ACCEPT = '.pdf,.doc,.docx,image/*,application/pdf,application/msword,application/vnd.openxmlformats-officedocument.wordprocessingml.document'

const fmtSize = (bytes: number) => {
  if (!bytes) return '—'
  if (bytes < 1024) return `${bytes} o`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} Ko`
  return `${(bytes / (1024 * 1024)).toFixed(1)} Mo`
}

interface Props {
  contactId: number
  title?: string
}

// "Contrats" : documents (PDF / Word / image) attachés à un contact.
const ContactDocuments: React.FC<Props> = ({ contactId, title }) => {
  const { t } = useTranslation()
  const typeLabel = (v: string) => t(`contacts.documents.types.${v}`, v)
  const heading = title ?? t('contacts.documents.title')
  const queryClient = useQueryClient()
  const fileRef = useRef<HTMLInputElement>(null)
  const [docType, setDocType] = useState('contract')
  const [busy, setBusy] = useState(false)

  const { data: documents = [], isLoading } = useQuery({
    queryKey: ['contact-documents', contactId],
    queryFn: () => apiService.getContactDocuments(contactId),
    enabled: Boolean(contactId),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiService.deleteContactDocument(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['contact-documents', contactId] })
      toast.success(t('contacts.documents.deleted'))
    },
    onError: () => toast.error(t('contacts.documents.deleteFailed')),
  })

  const handleFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return
    setBusy(true)
    try {
      for (const file of Array.from(files)) {
        if (file.size > 25 * 1024 * 1024) {
          toast.error(t('contacts.documents.tooLarge', { name: file.name }))
          continue
        }
        await apiService.uploadContactDocument(contactId, file, docType)
      }
      queryClient.invalidateQueries({ queryKey: ['contact-documents', contactId] })
      toast.success(t('contacts.documents.added'))
    } catch (e: any) {
      toast.error(e?.response?.data?.contact?.[0] || e?.response?.data?.file?.[0] || t('contacts.documents.uploadFailed'))
    } finally {
      setBusy(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  return (
    <div className="card">
      <div className="card-header flex items-center justify-between">
        <h3 className="text-lg font-medium flex items-center gap-2">
          <Paperclip className="h-5 w-5 text-brand-600" /> {heading}
        </h3>
      </div>
      <div className="card-content space-y-4">
        {/* Upload zone */}
        <div className="flex flex-wrap items-end gap-3 bg-gray-50 border border-dashed border-gray-300 rounded-lg p-4">
          <label className="flex flex-col text-xs text-gray-600 gap-1">
            {t('contacts.documents.type')}
            <select value={docType} onChange={(e) => setDocType(e.target.value)} className="input">
              {DOC_TYPE_VALUES.map(v => <option key={v} value={v}>{typeLabel(v)}</option>)}
            </select>
          </label>
          <input
            ref={fileRef}
            type="file"
            multiple
            accept={ACCEPT}
            className="hidden"
            onChange={(e) => handleFiles(e.target.files)}
          />
          <Button
            type="button"
            variant="primary"
            onClick={() => fileRef.current?.click()}
            disabled={busy}
            className="flex items-center"
          >
            {busy ? <LoadingSpinner size="sm" className="mr-2" /> : <Upload className="h-4 w-4 mr-2" />}
            {t('contacts.documents.add')}
          </Button>
          <p className="text-xs text-gray-400 w-full">
            {t('contacts.documents.uploadHint')}
          </p>
        </div>

        {/* Documents list */}
        {isLoading ? (
          <div className="flex justify-center py-6"><LoadingSpinner /></div>
        ) : documents.length === 0 ? (
          <p className="text-sm text-gray-400 text-center py-6">{t('contacts.documents.none')}</p>
        ) : (
          <ul className="divide-y divide-gray-100 border border-gray-200 rounded-lg">
            {documents.map((doc: any) => (
              <li key={doc.id} className="flex items-center gap-3 px-3 py-2">
                {doc.is_image
                  ? <ImageIcon className="h-5 w-5 text-gray-400 flex-shrink-0" />
                  : <FileText className="h-5 w-5 text-gray-400 flex-shrink-0" />}
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-medium text-gray-900 truncate">{doc.name}</div>
                  <div className="text-xs text-gray-500">
                    {typeLabel(doc.document_type)} · {doc.file_extension || ''} · {fmtSize(doc.file_size)}
                    {doc.created_at ? ` · ${formatDate(doc.created_at)}` : ''}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => apiService.viewContactDocument(doc.id)}
                  title={t('contacts.documents.view')}
                  className="p-1.5 text-gray-500 hover:text-brand-600"
                >
                  <Eye className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  onClick={() => apiService.downloadContactDocument(doc.id, doc.name)}
                  title={t('contacts.documents.download')}
                  className="p-1.5 text-gray-500 hover:text-green-600"
                >
                  <Download className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  onClick={() => {
                    if (window.confirm(t('contacts.documents.confirmDelete', { name: doc.name }))) deleteMutation.mutate(doc.id)
                  }}
                  title={t('contacts.documents.delete')}
                  className="p-1.5 text-gray-500 hover:text-red-600"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}

export default ContactDocuments
