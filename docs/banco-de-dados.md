# Banco de dados

> Gerado por `python manage.py db_diagram` a partir dos modelos. Não edite à mão: um teste
> confere se este arquivo corresponde ao código.

Como ler: `||` é exatamente um, `|o` é zero ou um e `o{` é zero ou muitos.

`StockMovement` e `Entry` também apontam para a operação que os gerou (venda, compra, recebimento
ou fechamento de comissão) por uma relação genérica, `source_type` e `source_id`, que não aparece
como linha nos diagramas.

## Visão geral

As ligações com `User`, que indicam o responsável por cada operação, ficam só nos diagramas por área.

```mermaid
erDiagram
    Category ||--o{ Product : "categoria"
    Brand |o--o{ Product : "marca"
    Product ||--o{ StockMovement : "produto"
    Supplier ||--o{ PurchaseOrder : "fornecedor"
    PurchaseOrder ||--o{ PurchaseOrderItem : "pedido de compra"
    Product ||--o{ PurchaseOrderItem : "produto"
    PurchaseOrder ||--o{ Receipt : "pedido de compra"
    Supplier |o--o{ Entry : "fornecedor"
    Customer |o--o{ Entry : "cliente"
    CashSession ||--o{ CashMovement : "caixa"
    Sale ||--o{ Payment : "venda"
    CashSession ||--o{ Sale : "caixa"
    Customer |o--o{ Sale : "cliente"
    Sale ||--o{ SaleItem : "venda"
    Product ||--o{ SaleItem : "produto"
    Sale ||--o{ SaleReturn : "venda"
    SaleReturn ||--o{ SaleReturnItem : "devolução"
    SaleItem ||--o{ SaleReturnItem : "item da venda"
    Employee ||--o{ CategoryRate : "funcionário"
    Category ||--o{ CategoryRate : "categoria"
    Employee ||--o{ CommissionClosing : "funcionário"
    CommissionClosing ||--o{ CommissionItem : "fechamento de comissão"
    Sale ||--o{ CommissionItem : "venda"
    Employee ||--o{ Goal : "funcionário"
    Payroll ||--o{ PayrollItem : "folha de pagamento"
    Employee ||--o{ PayrollItem : "funcionário"
```

## Sistema (`core`)

```mermaid
erDiagram
    User |o--o{ AuditLog : "usuário"
    AuditLog {
        bigint id PK "ID"
        datetime created_at "data"
        bigint user_id FK "usuário"
        char action "ação"
        char entity "cadastro"
        char object_id
        char object_label "registro"
        json changes "alterações"
        genericipaddress ip "endereço de rede"
    }
    StoreSettings {
        bigint id PK "ID"
        char name "nome da loja"
        char cnpj "CNPJ"
        char phone "telefone"
        char email "e-mail"
        char address "endereço"
        char city "cidade"
        char state "UF"
        decimal max_seller_discount "desconto máximo do vendedor (%)"
        decimal debit_fee "taxa do débito (%)"
        decimal credit_fee "taxa do crédito à vista (%)"
        decimal installment_fee "taxa do crédito parcelado (%)"
    }
```

## Usuários (`accounts`)

```mermaid
erDiagram
    LoginAttempt {
        bigint id PK "ID"
        char user_key "identificador do usuário"
        genericipaddress ip "endereço de rede"
        datetime created_at "data"
    }
    User {
        bigint id PK "ID"
        char password "senha"
        datetime last_login "último login"
        boolean is_superuser "status de superusuário"
        char username UK "usuário"
        char first_name "primeiro nome"
        char last_name "último nome"
        char email "endereço de email"
        boolean is_staff "membro da equipe"
        boolean is_active "ativo"
        datetime date_joined "data de registro"
        char role "perfil"
    }
```

## Catálogo (`catalog`)

```mermaid
erDiagram
    Category ||--o{ Product : "categoria"
    Brand |o--o{ Product : "marca"
    Brand {
        bigint id PK "ID"
        datetime created_at "criado em"
        datetime updated_at "atualizado em"
        boolean is_active "ativo"
        char name "nome"
    }
    Category {
        bigint id PK "ID"
        datetime created_at "criado em"
        datetime updated_at "atualizado em"
        boolean is_active "ativo"
        char name "nome"
    }
    Product {
        bigint id PK "ID"
        datetime created_at "criado em"
        datetime updated_at "atualizado em"
        boolean is_active "ativo"
        char name "nome"
        char sku UK "SKU"
        char barcode UK "código de barras"
        bigint category_id FK "categoria"
        bigint brand_id FK "marca"
        text description "descrição"
        decimal cost "custo"
        decimal price "preço de venda"
        positiveinteger min_stock "estoque mínimo"
        positiveinteger stock "saldo em estoque"
        file photo "foto"
    }
```

## Clientes e fornecedores (`partners`)

```mermaid
erDiagram
    Customer {
        bigint id PK "ID"
        datetime created_at "criado em"
        datetime updated_at "atualizado em"
        boolean is_active "ativo"
        char email "e-mail"
        char phone "telefone"
        char zip_code "CEP"
        char street "logradouro"
        char number "número"
        char complement "complemento"
        char district "bairro"
        char city "cidade"
        char state "UF"
        text notes "observações"
        char person_type "tipo"
        char name "nome ou razão social"
        char document UK "CPF/CNPJ"
        date birth_date "data de nascimento"
        datetime anonymized_at "anonimizado em"
    }
    Supplier {
        bigint id PK "ID"
        datetime created_at "criado em"
        datetime updated_at "atualizado em"
        boolean is_active "ativo"
        char email "e-mail"
        char phone "telefone"
        char zip_code "CEP"
        char street "logradouro"
        char number "número"
        char complement "complemento"
        char district "bairro"
        char city "cidade"
        char state "UF"
        text notes "observações"
        char name "razão social"
        char trade_name "nome fantasia"
        char cnpj UK "CNPJ"
        char contact_name "pessoa de contato"
        positivesmallinteger payment_days "prazo de pagamento (dias)"
    }
```

## Estoque (`inventory`)

```mermaid
erDiagram
    Product ||--o{ StockMovement : "produto"
    User |o--o{ StockMovement : "usuário"
    StockMovement {
        bigint id PK "ID"
        datetime created_at "data"
        bigint product_id FK "produto"
        char kind "tipo"
        integer quantity "quantidade"
        decimal unit_cost "custo unitário"
        positiveinteger balance_after "saldo após"
        char reason "motivo"
        bigint user_id FK "usuário"
        bigint source_type_id FK "tipo de conteúdo"
        positivebiginteger source_id
    }
```

## Compras (`purchasing`)

```mermaid
erDiagram
    Supplier ||--o{ PurchaseOrder : "fornecedor"
    User ||--o{ PurchaseOrder : "criado por"
    PurchaseOrder ||--o{ PurchaseOrderItem : "pedido de compra"
    Product ||--o{ PurchaseOrderItem : "produto"
    PurchaseOrder ||--o{ Receipt : "pedido de compra"
    User ||--o{ Receipt : "usuário"
    PurchaseOrder {
        bigint id PK "ID"
        bigint supplier_id FK "fornecedor"
        char status "situação"
        date expected_date "previsão de entrega"
        text notes "observações"
        bigint created_by_id FK "criado por"
        datetime created_at "criado em"
        datetime sent_at "enviado em"
    }
    PurchaseOrderItem {
        bigint id PK "ID"
        bigint order_id FK "pedido de compra"
        bigint product_id FK "produto"
        positiveinteger quantity "quantidade"
        decimal unit_cost "custo unitário"
        positiveinteger received "recebido"
    }
    Receipt {
        bigint id PK "ID"
        bigint order_id FK "pedido de compra"
        datetime created_at "data"
        bigint user_id FK "usuário"
        char invoice_number "nota fiscal do fornecedor"
    }
```

## Financeiro (`finance`)

```mermaid
erDiagram
    Supplier |o--o{ Entry : "fornecedor"
    Customer |o--o{ Entry : "cliente"
    User |o--o{ Entry : "usuário"
    Entry {
        bigint id PK "ID"
        char kind "tipo"
        char status "situação"
        char category "categoria"
        char description "descrição"
        decimal amount "valor"
        decimal fee "taxa do cartão"
        date due_date "vencimento"
        bigint supplier_id FK "fornecedor"
        bigint customer_id FK "cliente"
        text notes "observações"
        date paid_on "quitada em"
        decimal paid_amount "valor quitado"
        char method "forma"
        boolean locked
        bigint created_by_id FK "usuário"
        datetime created_at "criada em"
        bigint source_type_id FK "tipo de conteúdo"
        positivebiginteger source_id
    }
```

## Vendas (`sales`)

```mermaid
erDiagram
    CashSession ||--o{ CashMovement : "caixa"
    User ||--o{ CashMovement : "usuário"
    User ||--o{ CashSession : "operador"
    Sale ||--o{ Payment : "venda"
    CashSession ||--o{ Sale : "caixa"
    User ||--o{ Sale : "vendedor"
    Customer |o--o{ Sale : "cliente"
    User |o--o{ Sale : "usuário"
    Sale ||--o{ SaleItem : "venda"
    Product ||--o{ SaleItem : "produto"
    Sale ||--o{ SaleReturn : "venda"
    User ||--o{ SaleReturn : "usuário"
    SaleReturn ||--o{ SaleReturnItem : "devolução"
    SaleItem ||--o{ SaleReturnItem : "item da venda"
    CashMovement {
        bigint id PK "ID"
        bigint session_id FK "caixa"
        char kind "tipo"
        decimal amount "valor"
        char reason "motivo"
        bigint user_id FK "usuário"
        datetime created_at "data"
    }
    CashSession {
        bigint id PK "ID"
        bigint user_id FK "operador"
        datetime opened_at "abertura"
        decimal opening_amount "troco inicial"
        datetime closed_at "fechamento"
        decimal expected_amount "dinheiro esperado"
        decimal counted_amount "dinheiro contado"
        char notes "observações"
    }
    Payment {
        bigint id PK "ID"
        bigint sale_id FK "venda"
        char method "forma"
        decimal amount "valor"
        positivesmallinteger installments "parcelas"
    }
    Sale {
        bigint id PK "ID"
        uuid request_id UK
        char status "situação"
        bigint session_id FK "caixa"
        bigint seller_id FK "vendedor"
        bigint customer_id FK "cliente"
        datetime created_at "data"
        decimal subtotal
        decimal discount "desconto"
        decimal total
        decimal change "troco"
        decimal returned "devolvido"
        datetime canceled_at "cancelada em"
        bigint canceled_by_id FK "usuário"
        char cancel_reason "motivo do cancelamento"
    }
    SaleItem {
        bigint id PK "ID"
        bigint sale_id FK "venda"
        bigint product_id FK "produto"
        positiveinteger quantity "quantidade"
        decimal unit_price "preço unitário"
        decimal unit_cost "custo unitário"
        decimal discount "desconto"
        decimal total
        positiveinteger returned_quantity "quantidade devolvida"
        decimal returned_discount "desconto devolvido"
        decimal returned_total "valor devolvido"
    }
    SaleReturn {
        bigint id PK "ID"
        bigint sale_id FK "venda"
        bigint user_id FK "usuário"
        datetime created_at "data"
        char reason "motivo"
        char method "forma da devolução"
        decimal total "valor devolvido"
    }
    SaleReturnItem {
        bigint id PK "ID"
        bigint sale_return_id FK "devolução"
        bigint item_id FK "item da venda"
        positiveinteger quantity "quantidade"
        decimal total
    }
```

## RH e comissões (`hr`)

```mermaid
erDiagram
    Employee ||--o{ CategoryRate : "funcionário"
    Category ||--o{ CategoryRate : "categoria"
    Employee ||--o{ CommissionClosing : "funcionário"
    User ||--o{ CommissionClosing : "usuário"
    CommissionClosing ||--o{ CommissionItem : "fechamento de comissão"
    Sale ||--o{ CommissionItem : "venda"
    User |o--o| Employee : "usuário do sistema"
    Employee ||--o{ Goal : "funcionário"
    User ||--o{ Payroll : "gerada por"
    Payroll ||--o{ PayrollItem : "folha de pagamento"
    Employee ||--o{ PayrollItem : "funcionário"
    CategoryRate {
        bigint id PK "ID"
        bigint employee_id FK "funcionário"
        bigint category_id FK "categoria"
        decimal rate "comissão (%)"
    }
    CommissionClosing {
        bigint id PK "ID"
        bigint employee_id FK "funcionário"
        date month "mês"
        decimal previous_balance "saldo do fechamento anterior"
        decimal total
        bigint created_by_id FK "usuário"
        datetime created_at "fechada em"
        datetime canceled_at "desfeita em"
    }
    CommissionItem {
        bigint id PK "ID"
        bigint closing_id FK "fechamento de comissão"
        bigint sale_id FK "venda"
        boolean is_reversal "estorno"
        decimal base "valor vendido"
        decimal amount "comissão"
        json rates "percentuais"
    }
    Employee {
        bigint id PK "ID"
        datetime created_at "criado em"
        datetime updated_at "atualizado em"
        boolean is_active "ativo"
        char name "nome"
        char cpf UK "CPF"
        char phone "telefone"
        char position "cargo"
        date hired_on "admissão"
        decimal salary "salário mensal"
        bigint user_id FK, UK "usuário do sistema"
        decimal commission_rate "comissão padrão (%)"
    }
    Goal {
        bigint id PK "ID"
        bigint employee_id FK "funcionário"
        date month "mês"
        decimal amount "meta"
    }
    Payroll {
        bigint id PK "ID"
        date month "mês"
        decimal total
        bigint created_by_id FK "gerada por"
        datetime created_at "gerada em"
        datetime canceled_at "desfeita em"
    }
    PayrollItem {
        bigint id PK "ID"
        bigint payroll_id FK "folha de pagamento"
        bigint employee_id FK "funcionário"
        decimal salary "salário mensal"
        positivesmallinteger days "dias"
        decimal amount "valor"
    }
```
