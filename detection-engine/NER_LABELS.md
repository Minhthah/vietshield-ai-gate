# Nhãn NER của mô hình Tầng 2

Mô hình: `OpenMed/OpenMed-PII-Vietnamese-SuperClinical-Base-184M-v1` (kiến trúc `deberta-v2`, 76 nhãn BIO, tokenizer `DebertaV2Tokenizer`, is_fast=True).
File này do `scripts/dump_ner_labels.py` sinh tự động từ `model.config.id2label`; bảng ánh xạ nằm trong `tier2_vn_ner.py` (`LABEL_TO_TYPE`, `UNMAPPED_LABELS`).

**Lưu ý quan trọng:** mô hình KHÔNG có nhãn y tế/bệnh/thuốc. `MEDICAL_INFO` chỉ đến từ heuristic lite.

## Đã ánh xạ

| Nhãn mô hình | Type dự án | id (BIO) |
|---|---|---|
| `BANKACCOUNT` | `FINANCIAL_INFO` | 4:B-BANKACCOUNT |
| `BUILDINGNUMBER` | `VN_ADDRESS` | 7:B-BUILDINGNUMBER |
| `CITY` | `VN_ADDRESS` | 8:B-CITY, 58:I-CITY |
| `COUNTY` | `VN_ADDRESS` | 9:B-COUNTY, 59:I-COUNTY |
| `CREDITCARD` | `BANK_CARD` | 10:B-CREDITCARD |
| `CVV` | `SECRET_KEY` | 16:B-CVV |
| `DATEOFBIRTH` | `DATE_OF_BIRTH` | 18:B-DATEOFBIRTH, 63:I-DATEOFBIRTH |
| `EMAIL` | `EMAIL` | 19:B-EMAIL |
| `FIRSTNAME` | `VN_PERSON` | 22:B-FIRSTNAME |
| `IBAN` | `FINANCIAL_INFO` | 26:B-IBAN |
| `LASTNAME` | `VN_PERSON` | 31:B-LASTNAME |
| `MIDDLENAME` | `VN_PERSON` | 35:B-MIDDLENAME |
| `ORGANIZATION` | `ORG_NAME` | 38:B-ORGANIZATION, 68:I-ORGANIZATION |
| `PASSWORD` | `SECRET_KEY` | 39:B-PASSWORD |
| `PHONE` | `VN_PHONE` | 40:B-PHONE, 69:I-PHONE |
| `PIN` | `SECRET_KEY` | 41:B-PIN |
| `SECONDARYADDRESS` | `VN_ADDRESS` | 43:B-SECONDARYADDRESS, 70:I-SECONDARYADDRESS |
| `STATE` | `VN_ADDRESS` | 46:B-STATE, 72:I-STATE |
| `STREET` | `VN_ADDRESS` | 47:B-STREET, 73:I-STREET |
| `ZIPCODE` | `VN_ADDRESS` | 54:B-ZIPCODE |

`CITY`/`COUNTY`/`STATE` chỉ được giữ khi nằm trong một cụm địa chỉ có `STREET`/`BUILDINGNUMBER`/`SECONDARYADDRESS`/`ZIPCODE` hoặc có ≥ 2 phần khác nhau ("Hà Nội" đứng một mình không bị che).

`PASSWORD`/`PIN`/`CVV` → `SECRET_KEY` (gây **BLOCK**) và `DATEOFBIRTH` → `DATE_OF_BIRTH` **chỉ được giữ khi có từ khóa ngay trước** (mật khẩu/password/pin/cvv...; ngày sinh/DOB...) trong 32 ký tự và không có chữ số khác chen giữa (`KEYWORD_REQUIRED` trong `tier2_vn_ner.py`). Quyết định nhóm: KHÔNG ánh xạ `AMOUNT`, `SSN`.

## Chưa ánh xạ (cần nhóm quyết định)

| Nhãn mô hình | Lý do chưa ánh xạ | id (BIO) |
|---|---|---|
| `ACCOUNTNAME` | Tên loại tài khoản (vd 'Tài khoản tiết kiệm'), không phải PII. | 1:B-ACCOUNTNAME, 55:I-ACCOUNTNAME |
| `AGE` | Không định danh trực tiếp. | 2:B-AGE, 56:I-AGE |
| `AMOUNT` | Quyết định nhóm: KHÔNG ánh xạ (số tiền không định danh cá nhân). | 3:B-AMOUNT, 57:I-AMOUNT |
| `BIC` | Mã ngân hàng, không phải dữ liệu cá nhân. | 5:B-BIC |
| `BITCOINADDRESS` | Hợp đồng chưa có type. | 6:B-BITCOINADDRESS |
| `CREDITCARDISSUER` | Tên hãng thẻ (Visa...), không phải PII. | 11:B-CREDITCARDISSUER |
| `CURRENCY` | Không phải PII. | 12:B-CURRENCY, 60:I-CURRENCY |
| `CURRENCYCODE` | Không phải PII. | 13:B-CURRENCYCODE |
| `CURRENCYNAME` | Không phải PII. | 14:B-CURRENCYNAME, 61:I-CURRENCYNAME |
| `CURRENCYSYMBOL` | Không phải PII. | 15:B-CURRENCYSYMBOL |
| `DATE` | Không định danh trực tiếp. | 17:B-DATE, 62:I-DATE |
| `ETHEREUMADDRESS` | Hợp đồng chưa có type. | 20:B-ETHEREUMADDRESS |
| `EYECOLOR` | Không định danh trực tiếp. | 21:B-EYECOLOR, 64:I-EYECOLOR |
| `GENDER` | Không định danh trực tiếp. | 23:B-GENDER, 65:I-GENDER |
| `GPSCOORDINATES` | Vị trí — VN_ADDRESS? cần quyết định. | 24:B-GPSCOORDINATES |
| `HEIGHT` | Không định danh trực tiếp. | 25:B-HEIGHT, 66:I-HEIGHT |
| `IMEI` | Hợp đồng chưa có type. | 27:B-IMEI |
| `IPADDRESS` | Hợp đồng chưa có type. | 28:B-IPADDRESS |
| `JOBDEPARTMENT` | Không định danh trực tiếp. | 29:B-JOBDEPARTMENT |
| `JOBTITLE` | Không định danh trực tiếp. | 30:B-JOBTITLE, 67:I-JOBTITLE |
| `LITECOINADDRESS` | Hợp đồng chưa có type. | 32:B-LITECOINADDRESS |
| `MACADDRESS` | Hợp đồng chưa có type. | 33:B-MACADDRESS |
| `MASKEDNUMBER` | Số đã che sẵn. | 34:B-MASKEDNUMBER |
| `OCCUPATION` | Không định danh trực tiếp. | 36:B-OCCUPATION |
| `ORDINALDIRECTION` | Hướng (Bắc/Nam), không phải PII. | 37:B-ORDINALDIRECTION |
| `PREFIX` | Ông/Bà/Mr — bản thân không phải PII (tên đi kèm đã có FIRSTNAME/LASTNAME). | 42:B-PREFIX |
| `SEX` | Không định danh trực tiếp. | 44:B-SEX |
| `SSN` | Quyết định nhóm: KHÔNG ánh xạ (không chắc mô hình học trên số VN; Tầng 1 đã bắt CCCD). | 45:B-SSN, 71:I-SSN |
| `TIME` | Không định danh trực tiếp. | 48:B-TIME, 74:I-TIME |
| `URL` | Không phải PII theo định nghĩa của dự án. | 49:B-URL |
| `USERAGENT` | Không phải PII. | 50:B-USERAGENT, 75:I-USERAGENT |
| `USERNAME` | Hợp đồng chưa có type. | 51:B-USERNAME |
| `VIN` | Số khung xe — chưa có type. | 52:B-VIN |
| `VRM` | Biển số xe — chưa có type. | 53:B-VRM |

## Báo cáo đánh giá của tác giả mô hình (classification_report.txt)

```
Classification Report for Vietnamese PII Detection
Model: microsoft/deberta-v3-base
============================================================

                  precision    recall  f1-score   support

     ACCOUNTNAME       0.69      0.82      0.75       191
             AGE       0.73      0.66      0.69       204
          AMOUNT       0.55      0.40      0.46       669
     BANKACCOUNT       0.83      0.91      0.87       230
             BIC       0.71      0.86      0.77        14
  BITCOINADDRESS       0.86      0.80      0.83        15
  BUILDINGNUMBER       0.62      0.76      0.68       344
            CITY       0.87      0.85      0.86       241
          COUNTY       0.52      0.71      0.60        78
      CREDITCARD       0.95      0.84      0.89       126
CREDITCARDISSUER       0.32      0.75      0.44         8
        CURRENCY       0.43      0.80      0.55       254
    CURRENCYCODE       0.36      0.66      0.47        32
    CURRENCYNAME       0.27      0.48      0.35        31
  CURRENCYSYMBOL       0.57      0.80      0.67         5
             CVV       0.77      0.77      0.77        13
            DATE       0.87      0.92      0.90      1096
     DATEOFBIRTH       0.92      0.96      0.94       147
           EMAIL       0.91      0.97      0.94       146
        EYECOLOR       0.57      1.00      0.73         4
       FIRSTNAME       0.68      0.60      0.64      2673
          GENDER       0.25      0.22      0.23        23
  GPSCOORDINATES       0.69      1.00      0.82         9
          HEIGHT       1.00      0.83      0.91         6
            IBAN       0.92      0.92      0.92       143
            IMEI       0.64      1.00      0.78         9
       IPADDRESS       0.91      1.00      0.95        20
   JOBDEPARTMENT       0.57      0.66      0.61       108
        JOBTITLE       0.35      0.46      0.40        72
        LASTNAME       0.62      0.68      0.65      2285
      MACADDRESS       0.62      1.00      0.77         5
    MASKEDNUMBER       0.16      0.23      0.19        22
      MIDDLENAME       0.85      0.93      0.89      1230
      OCCUPATION       0.53      0.24      0.33       119
ORDINALDIRECTION       0.26      0.23      0.24        31
    ORGANIZATION       0.68      0.75      0.71       649
        PASSWORD       0.83      0.88      0.86        17
           PHONE       0.97      0.98      0.98       454
             PIN       0.69      0.92      0.79        12
          PREFIX       0.89      0.94      0.91      1410
SECONDARYADDRESS       0.27      0.23      0.25        44
             SEX       0.00      0.00      0.00         1
             SSN       0.75      0.75      0.75       448
           STATE       0.51      0.74      0.60        43
          STREET       0.46      0.48      0.47       181
            TIME       0.66      0.86      0.75       363
             URL       0.83      0.71      0.77        14
        USERNAME       0.50      0.38      0.43        29
             VIN       0.56      0.82      0.67        11
             VRM       0.81      0.81      0.81        27
         ZIPCODE       0.81      0.74      0.77        23

       micro avg       0.72      0.75      0.73     14329
       macro avg       0.64      0.72      0.67     14329
    weighted avg       0.72      0.75      0.73     14329
```
