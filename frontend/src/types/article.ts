export interface Unit {
  id: number
  name: string
  category: string
  type: string
  company: number
  created_at: string
  updated_at: string
}

// Compte du plan comptable SCE (accounting.LedgerAccount). Les catégories
// d'articles s'imputent désormais dessus : c'est le seul plan que le moteur
// d'écritures sache lire, et donc le seul qui produise le bilan.
export interface AccountingAccount {
  id: number
  code: string
  name: string
  account_class: number
  account_class_display?: string
  statement: string
  statement_display?: string
  is_active: boolean
}

export interface Category {
  id: number
  name: string
  parent_category?: number
  parent_category_name?: string
  full_path: string
  force_removal_strategy: 'FIFO' | 'LIFO'
  costing_method: 'standard' | 'fifo' | 'avco'
  inventory_valuation: 'manual' | 'automated'
  income_account?: number
  expense_account?: number
  stock_input_account?: number
  stock_output_account?: number
  stock_valuation_account?: number
  company: number
  articles_count: number
  subcategories?: Category[]
  created_at: string
  updated_at: string
}

export interface Article {
  id: number
  name: string
  article_type: 'consumable' | 'stockable_product' | 'service'
  article_type_display: string
  category?: number
  category_name?: string
  can_be_sold: boolean
  can_be_purchased: boolean
  sale_price: string
  cost: string
  profit_margin: number
  profit_amount?: number
  barcode: string
  unit_of_measure?: number
  unit_of_measure_name?: string
  purchase_unit_of_measure?: number
  purchase_unit_of_measure_name?: string
  company: number
  created_at: string
  updated_at: string
}

export interface ArticleFormData {
  name: string
  article_type: 'consumable' | 'stockable_product' | 'service'
  category?: number
  can_be_sold: boolean
  can_be_purchased: boolean
  sale_price: string
  cost: string
  barcode: string
  unit_of_measure?: number
  purchase_unit_of_measure?: number
  /** Valeurs des champs ajoutés par la société (apps.customfields). */
  custom_data?: Record<string, any>
}

export interface CategoryFormData {
  name: string
  parent_category?: number
  force_removal_strategy: 'FIFO' | 'LIFO'
  costing_method: 'standard' | 'fifo' | 'avco'
  inventory_valuation: 'manual' | 'automated'
  income_account?: number
  expense_account?: number
  stock_input_account?: number
  stock_output_account?: number
  stock_valuation_account?: number
}

export interface UnitFormData {
  name: string
  category: string
  type: string
}

export interface AccountingAccountFormData {
  code: string
  name: string
  // La classe se déduit du premier chiffre du code côté serveur si elle n'est
  // pas fournie ; l'état (bilan / résultat) reste explicite.
  account_class?: number
  statement?: string
  is_active?: boolean
}

export interface ArticleStats {
  total_articles: number
  by_type: {
    [key: string]: {
      name: string
      count: number
    }
  }
  can_be_sold: number
  can_be_purchased: number
  with_barcode: number
}