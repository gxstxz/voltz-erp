"""Popula o banco com dados fictícios para demonstração.

Pode ser executado várias vezes: registros já existentes são mantidos.
"""

import random
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import User
from accounts.permissions import Role
from catalog.models import Brand, Category, Product
from core.demo import StoreSimulation, simulate_commissions
from core.models import StoreSettings
from core.text import cnpj_check_digits, cpf_check_digits, gtin_check_digit, normalize_search
from hr.models import CategoryRate, Employee
from inventory.models import StockMovement
from partners.models import Customer, Supplier
from purchasing.models import PurchaseOrder

PASSWORD = "voltz"

USERS = [
    ("admin", "Helena", "Prado", Role.ADMIN),
    ("gerente", "Marcos", "Teles", Role.MANAGER),
    ("vendedor", "Bianca", "Rocha", Role.SELLER),
    ("vendedor2", "Rafael", "Nunes", Role.SELLER),
    ("estoque", "Diego", "Furtado", Role.STOCK),
    ("financeiro", "Sônia", "Meireles", Role.FINANCE),
]

# usuário, cargo, admissão, salário, comissão (%), meta mensal.
# Os salários somam a folha mensal da simulação.
TEAM = [
    ("gerente", "Gerente", date(2022, 2, 14), "3000.00", "0.50", None),
    ("vendedor", "Vendedora", date(2023, 3, 6), "1650.00", "1.50", "40000.00"),
    ("vendedor2", "Vendedor", date(2024, 8, 19), "1650.00", "1.50", "35000.00"),
    ("estoque", "Estoquista", date(2023, 9, 4), "1700.00", "0", None),
    ("financeiro", "Assistente financeira", date(2022, 5, 2), "1800.00", "0", None),
]
# Acessórios têm margem alta e pagam mais; smartphones, menos.
CATEGORY_RATES = {"Capas e películas": "4.00", "Smartphones": "1.00"}

# categoria: (prefixo do SKU, estoque mínimo, [(produto, marca, custo, preço)])
CATALOG = {
    "Smartphones": ("CEL", 4, [
        ("Smartphone Orbe A1 128 GB", "Orbe", 720, 999),
        ("Smartphone Orbe A3 256 GB", "Orbe", 1090, 1499),
        ("Smartphone Orbe Pro 512 GB", "Orbe", 2980, 3999),
        ("Smartphone Nuvik Lite 128 GB", "Nuvik", 640, 899),
        ("Smartphone Nuvik Max 256 GB", "Nuvik", 1530, 2099),
        ("Smartphone Kairo Fold 512 GB", "Kairo", 4650, 6299),
    ]),
    "Notebooks e tablets": ("INF", 3, [
        ("Notebook Kairo 14 i5 16 GB", "Kairo", 2850, 3699),
        ("Notebook Kairo 15 i7 32 GB", "Kairo", 4700, 5999),
        ("Notebook Altum Gamer 16", "Altum", 5900, 7499),
        ("Chromebook Nuvik 11", "Nuvik", 1050, 1449),
        ("Tablet Orbe Tab 10 64 GB", "Orbe", 830, 1199),
        ("Tablet Orbe Tab 12 com caneta", "Orbe", 1990, 2699),
    ]),
    "Áudio": ("AUD", 8, [
        ("Fone Bluetooth Sonar Buds", "Sonar", 92, 179),
        ("Fone Bluetooth Sonar Buds Pro", "Sonar", 210, 379),
        ("Headphone Sonar Studio com cancelamento de ruído", "Sonar", 340, 599),
        ("Headset gamer Altum H5", "Altum", 138, 259),
        ("Caixa de som portátil Sonar Go", "Sonar", 125, 229),
        ("Caixa de som Sonar Festa 200 W", "Sonar", 610, 949),
        ("Soundbar Sonar 2.1", "Sonar", 395, 649),
        ("Microfone condensador USB Sonar Cast", "Sonar", 168, 299),
    ]),
    "Wearables": ("WEA", 5, [
        ("Smartwatch Orbe Watch 2", "Orbe", 420, 699),
        ("Smartwatch Orbe Watch Fit", "Orbe", 215, 379),
        ("Pulseira inteligente Nuvik Band", "Nuvik", 88, 169),
        ("Relógio esportivo Kairo Trail com GPS", "Kairo", 690, 1099),
    ]),
    "Periféricos": ("PER", 8, [
        ("Mouse sem fio Altum M1", "Altum", 38, 79),
        ("Mouse gamer Altum M7 RGB", "Altum", 96, 189),
        ("Teclado sem fio Altum K1", "Altum", 62, 119),
        ("Teclado mecânico Altum K7", "Altum", 182, 329),
        ("Webcam Full HD Altum Vision", "Altum", 105, 199),
        ("Monitor Kairo 24 pol. Full HD", "Kairo", 490, 749),
        ("Monitor Kairo 27 pol. QHD 165 Hz", "Kairo", 1060, 1549),
        ("Mousepad estendido Altum", "Altum", 22, 59),
    ]),
    "Carregadores e cabos": ("CAB", 20, [
        ("Carregador USB-C 20 W", "Tomada", 24, 59),
        ("Carregador USB-C 45 W", "Tomada", 52, 109),
        ("Carregador GaN 65 W com 3 portas", "Tomada", 98, 199),
        ("Carregador veicular duplo 30 W", "Tomada", 27, 69),
        ("Carregador sem fio 15 W", "Tomada", 45, 99),
        ("Power bank 10.000 mAh", "Tomada", 58, 119),
        ("Power bank 20.000 mAh", "Tomada", 94, 189),
        ("Cabo USB-C para USB-C 1 m", "Tomada", 9, 29),
        ("Cabo USB-C para USB-C 2 m trançado", "Tomada", 15, 49),
        ("Cabo HDMI 2.1 2 m", "Tomada", 21, 59),
    ]),
    "Capas e películas": ("CAP", 20, [
        ("Capa transparente Orbe A1", "Casulo", 7, 29),
        ("Capa transparente Orbe A3", "Casulo", 7, 29),
        ("Capa antichoque Orbe Pro", "Casulo", 19, 69),
        ("Capa antichoque Nuvik Max", "Casulo", 17, 59),
        ("Película de vidro Orbe A1", "Casulo", 4, 25),
        ("Película de vidro Orbe Pro", "Casulo", 6, 35),
        ("Película de privacidade Nuvik Max", "Casulo", 9, 45),
        ("Capa para notebook 14 pol.", "Casulo", 28, 79),
    ]),
    "Casa inteligente": ("CAS", 6, [
        ("Lâmpada inteligente colorida 9 W", "Lumo", 23, 55),
        ("Tomada inteligente 16 A", "Lumo", 34, 79),
        ("Câmera de segurança Wi-Fi interna", "Lumo", 97, 189),
        ("Câmera de segurança Wi-Fi externa", "Lumo", 158, 299),
        ("Fechadura digital com biometria", "Lumo", 430, 699),
        ("Assistente de voz Lumo Mini", "Lumo", 142, 249),
    ]),
    "Armazenamento": ("ARM", 8, [
        ("SSD externo 1 TB USB-C", "Altum", 310, 479),
        ("SSD NVMe 1 TB", "Altum", 285, 429),
        ("Cartão microSD 128 GB", "Altum", 34, 75),
        ("Pen drive 64 GB USB 3.2", "Altum", 19, 45),
    ]),
}  # fmt: skip

FIRST_NAMES = (
    "Ana Beatriz Caio Daniela Eduardo Fernanda Gustavo Heloísa Igor Juliana Kléber Larissa "
    "Mateus Natália Otávio Patrícia Rafael Sabrina Tiago Vanessa"
).split()
LAST_NAMES = (
    "Almeida Barbosa Cardoso Duarte Esteves Farias Gonçalves Lacerda Machado Nogueira Peixoto "
    "Queiroz Ribeiro Siqueira Tavares Vasconcelos"
).split()
COMPANIES = [
    "Papelaria Ponto Certo",
    "Clínica Bem Viver",
    "Escola Novo Horizonte",
    "Contábil Duas Pontes",
    "Restaurante Panela de Barro",
    "Estúdio Traço Livre",
]
CITIES = [
    ("São Paulo", "SP", "11", "01"),
    ("Campinas", "SP", "19", "13"),
    ("Santos", "SP", "13", "11"),
    ("Rio de Janeiro", "RJ", "21", "20"),
    ("Belo Horizonte", "MG", "31", "30"),
]
STREETS = ["Rua das Acácias", "Avenida Central", "Rua do Mercado", "Rua Sete", "Alameda dos Ipês"]
DISTRICTS = ["Centro", "Jardim Primavera", "Vila Nova", "Boa Vista"]
SUPPLIERS = [
    ("Orbe Brasil Comércio de Eletrônicos Ltda.", "Orbe Distribuidora", "Renata Lins", 30),
    ("Nuvik Importação S.A.", "Nuvik Atacado", "Paulo Sena", 28),
    ("Kairo Tecnologia Ltda.", "Kairo Tech", "Lívia Braga", 45),
    ("Sonar Áudio Indústria Ltda.", "Sonar Áudio", "César Motta", 30),
    ("Altum Periféricos Ltda.", "Altum", "Joana Reis", 21),
    ("Tomada Acessórios Elétricos Ltda.", "Tomada Acessórios", "Wagner Pires", 15),
    ("Casulo Capas e Películas Ltda.", "Casulo", "Débora Assis", 15),
    ("Lumo Automação Residencial Ltda.", "Lumo Casa", "Ivan Couto", 30),
]


class Command(BaseCommand):
    help = "Cria dados fictícios de demonstração."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dias", type=int, default=180, help="Dias de histórico a simular (padrão: 180)."
        )

    def handle(self, *args, **options):
        if not settings.DEBUG and not settings.TESTING:
            raise CommandError("seed_demo cria usuários com senha conhecida: use só com DEBUG=True.")
        self.random = random.Random(2026)
        with transaction.atomic():
            self.seed_store()
            self.seed_users()
            self.seed_catalog()
            self.seed_suppliers()
            self.seed_customers()
            # Antes da simulação, que gera a folha todo mês.
            goals = self.seed_team()
            # O histórico precisa estar em ordem de data: só é criado em um banco sem operação.
            if StockMovement.objects.exists() or PurchaseOrder.objects.exists():
                self.stdout.write("Já existem movimentações: o histórico simulado não foi criado.")
            else:
                self.stdout.write("Simulando a operação da loja. Leva alguns segundos...")
                skus = [
                    f"{prefix}-{index:03d}"
                    for prefix, _, products in CATALOG.values()
                    for index in range(1, len(products) + 1)
                ]
                StoreSimulation(max(options["dias"], 1), skus).run()
            if goals:
                accountant = User.objects.get(username="financeiro")
                simulate_commissions(goals, accountant)
        self.stdout.write(
            self.style.SUCCESS(
                f"Pronto: {Product.objects.count()} produtos, {Customer.objects.count()} clientes, "
                f"{Supplier.objects.count()} fornecedores."
            )
        )
        self.stdout.write(
            f"Usuários: {', '.join(u[0] for u in USERS)} | senha dos criados agora: {PASSWORD}"
        )

    def digits(self, size):
        return "".join(self.random.choice("0123456789") for _ in range(size))

    def cnpj(self):
        body = self.digits(8) + "0001"
        return body + cnpj_check_digits(body)

    def address(self):
        city, state, area, zip_prefix = self.random.choice(CITIES)
        return area, {
            "zip_code": zip_prefix + self.digits(3) + "000",
            "street": self.random.choice(STREETS),
            "number": str(self.random.randint(10, 1900)),
            "district": self.random.choice(DISTRICTS),
            "city": city,
            "state": state,
        }

    def seed_store(self):
        StoreSettings.objects.get_or_create(
            pk=1,
            defaults={
                "cnpj": self.cnpj(),
                "phone": "1130000000",
                "email": "contato@voltz.example",
                "address": "Avenida Central, 500",
                "city": "São Paulo",
                "state": "SP",
                "debit_fee": Decimal("1.39"),
                "credit_fee": Decimal("3.15"),
                "installment_fee": Decimal("4.20"),
            },
        )

    def seed_users(self):
        for username, first_name, last_name, role in USERS:
            if not User.objects.filter(username=username).exists():
                User.objects.create_user(
                    username,
                    f"{username}@voltz.example",
                    PASSWORD,
                    first_name=first_name,
                    last_name=last_name,
                    role=role,
                )

    def seed_team(self):
        users = {user.username: user for user in User.objects.all()}
        goals = {}
        for username, position, hired_on, salary, rate, goal in TEAM:
            user = users[username]
            if Employee.objects.filter(user=user).exists():
                continue
            body = self.digits(9)
            employee = Employee.objects.create(
                name=str(user),
                cpf=body + cpf_check_digits(body),
                phone=f"119{self.digits(8)}",
                position=position,
                hired_on=hired_on,
                salary=Decimal(salary),
                user=user,
                commission_rate=Decimal(rate),
            )
            if user.role == Role.SELLER:
                for name, category_rate in CATEGORY_RATES.items():
                    category = Category.objects.get(name=name)
                    CategoryRate.objects.create(
                        employee=employee, category=category, rate=Decimal(category_rate)
                    )
            if Decimal(rate):
                goals[employee] = Decimal(goal) if goal else None
        return goals

    def seed_catalog(self):
        serial = 0
        for category_name, (prefix, min_stock, products) in CATALOG.items():
            category, _ = Category.objects.get_or_create(name=category_name)
            for index, (name, brand_name, cost, price) in enumerate(products, start=1):
                serial += 1
                brand, _ = Brand.objects.get_or_create(name=brand_name)
                # Prefixo 200: faixa GS1 de uso interno, nunca de um produto real.
                body = f"200{serial:09d}"
                Product.objects.get_or_create(
                    sku=f"{prefix}-{index:03d}",
                    defaults={
                        "name": name,
                        "barcode": body + gtin_check_digit(body),
                        "category": category,
                        "brand": brand,
                        "cost": Decimal(cost),
                        "price": Decimal(price) - Decimal("0.10"),
                        "min_stock": min_stock,
                    },
                )

    def seed_suppliers(self):
        for name, trade_name, contact, days in SUPPLIERS:
            area, address = self.address()
            slug = normalize_search(trade_name).replace(" ", "")
            Supplier.objects.get_or_create(
                name=name,
                defaults={
                    "trade_name": trade_name,
                    "cnpj": self.cnpj(),
                    "contact_name": contact,
                    "payment_days": days,
                    "phone": f"{area}3{self.digits(7)}",
                    "email": f"vendas@{slug}.example",
                    **address,
                },
            )

    def seed_customers(self):
        names = [f"{first} {last}" for first in FIRST_NAMES for last in LAST_NAMES]
        for name in self.random.sample(names, 34):
            area, address = self.address()
            body = self.digits(9)
            slug = normalize_search(name).replace(" ", ".")
            Customer.objects.get_or_create(
                name=name,
                defaults={
                    "document": body + cpf_check_digits(body),
                    "birth_date": date(1960, 1, 1) + timedelta(days=self.random.randint(0, 16000)),
                    "phone": f"{area}9{self.digits(8)}",
                    "email": f"{slug}@cliente.example",
                    **address,
                },
            )
        for name in COMPANIES:
            area, address = self.address()
            slug = normalize_search(name).replace(" ", "")
            Customer.objects.get_or_create(
                name=name,
                defaults={
                    "person_type": Customer.PersonType.COMPANY,
                    "document": self.cnpj(),
                    "phone": f"{area}3{self.digits(7)}",
                    "email": f"compras@{slug}.example",
                    **address,
                },
            )
